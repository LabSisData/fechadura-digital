"""Apresentação X11 de pixels BGRX; não captura, detecta nem autoriza pessoas."""
import ctypes as C
from ctypes.util import find_library

import cv2
import numpy as np
import time


class _XImage(C.Structure):
    # Prefixo público de XImage em Xlib.h; XCreateImage aloca a estrutura completa.
    _fields_=[('width',C.c_int),('height',C.c_int),('xoffset',C.c_int),('format',C.c_int),
              ('data',C.c_void_p),('byte_order',C.c_int),('bitmap_unit',C.c_int),
              ('bitmap_bit_order',C.c_int),('bitmap_pad',C.c_int),('depth',C.c_int),
              ('bytes_per_line',C.c_int),('bits_per_pixel',C.c_int),
              ('red_mask',C.c_ulong),('green_mask',C.c_ulong),('blue_mask',C.c_ulong)]


class _ShmInfo(C.Structure):
    _fields_=[('shmseg',C.c_ulong),('shmid',C.c_int),('shmaddr',C.c_void_p),('readOnly',C.c_int)]


class X11Video:
    def __init__(self, window):
        # Only this GUI process is tuned; the inference service keeps its settings.
        cv2.setUseOptimized(True)
        cv2.setNumThreads(1)
        widget=window
        window=widget.winfo_id()
        # This round trip flushes Tk's XCreateWindow before our separate connection
        # refers to the drawable. Otherwise XCreateGC can race with Tk's buffer.
        widget.winfo_pointerxy()
        display_name=widget.winfo_screen().encode()
        self.lib=C.CDLL(find_library('X11') or 'libX11.so.6')
        signatures={
            'XOpenDisplay':(C.c_void_p,[C.c_char_p]),
            'XDefaultScreen':(C.c_int,[C.c_void_p]),
            'XDefaultVisual':(C.c_void_p,[C.c_void_p,C.c_int]),
            'XDefaultDepth':(C.c_int,[C.c_void_p,C.c_int]),
            'XCreateGC':(C.c_void_p,[C.c_void_p,C.c_ulong,C.c_ulong,C.c_void_p]),
            'XFreeGC':(C.c_int,[C.c_void_p,C.c_void_p]),
            'XCreateImage':(C.POINTER(_XImage),[C.c_void_p,C.c_void_p,C.c_uint,C.c_int,C.c_int,
                                            C.c_void_p,C.c_uint,C.c_uint,C.c_int,C.c_int]),
            'XDestroyImage':(C.c_int,[C.POINTER(_XImage)]),
            'XPutImage':(C.c_int,[C.c_void_p,C.c_ulong,C.c_void_p,C.POINTER(_XImage),
                                C.c_int,C.c_int,C.c_int,C.c_int,C.c_uint,C.c_uint]),
            'XFlush':(C.c_int,[C.c_void_p]),'XCloseDisplay':(C.c_int,[C.c_void_p]),
            'XSync':(C.c_int,[C.c_void_p,C.c_int]),
            'XSetErrorHandler':(C.c_void_p,[C.c_void_p])}
        for name,(result,args) in signatures.items():
            fn=getattr(self.lib,name);fn.restype=result;fn.argtypes=args
        self.display=self.lib.XOpenDisplay(display_name)
        self.window=window
        self.image=None
        self.gc=None
        self.pixels=None
        self.size=None
        self.ext=None
        self.shm_info=None
        self.shm_address=None
        self.shm_attached=False
        if not self.display:
            raise RuntimeError('X11 indisponível')
        screen=self.lib.XDefaultScreen(self.display)
        self.visual=self.lib.XDefaultVisual(self.display,screen)
        self.depth=self.lib.XDefaultDepth(self.display,screen)
        if self.depth not in (24,32):
            self.close()
            raise RuntimeError('Visual X11 incompatível com BGRX')
        self.gc=self.lib.XCreateGC(self.display,self.window,0,None)
        if not self.gc:
            self.close()
            raise RuntimeError('Não foi possível criar o contexto X11')
        self._setup_shm()

    def _setup_shm(self):
        try:
            ext=C.CDLL(find_library('Xext') or 'libXext.so.6')
            signatures={
                'XShmQueryExtension':(C.c_int,[C.c_void_p]),
                'XShmCreateImage':(C.POINTER(_XImage),[C.c_void_p,C.c_void_p,C.c_uint,C.c_int,
                                                     C.c_void_p,C.POINTER(_ShmInfo),C.c_uint,C.c_uint]),
                'XShmAttach':(C.c_int,[C.c_void_p,C.POINTER(_ShmInfo)]),
                'XShmDetach':(C.c_int,[C.c_void_p,C.POINTER(_ShmInfo)]),
                'XShmPutImage':(C.c_int,[C.c_void_p,C.c_ulong,C.c_void_p,C.POINTER(_XImage),
                                        C.c_int,C.c_int,C.c_int,C.c_int,C.c_uint,C.c_uint,C.c_int])}
            for name,(result,args) in signatures.items():
                fn=getattr(ext,name);fn.restype=result;fn.argtypes=args
            if not ext.XShmQueryExtension(self.display):
                return
            self.sys=C.CDLL(None,use_errno=True)
            for name,result,args in (
                ('shmget',C.c_int,[C.c_int,C.c_size_t,C.c_int]),
                ('shmat',C.c_void_p,[C.c_int,C.c_void_p,C.c_int]),
                ('shmdt',C.c_int,[C.c_void_p]),
                ('shmctl',C.c_int,[C.c_int,C.c_int,C.c_void_p])):
                fn=getattr(self.sys,name);fn.restype=result;fn.argtypes=args
            self.ext=ext
        except (OSError,AttributeError):
            self.ext=None

    def _shared_image(self,width,height):
        if self.ext is None:
            return False
        self.shm_info=_ShmInfo(0,-1,None,0)
        self.image=self.ext.XShmCreateImage(self.display,self.visual,self.depth,2,None,
                                           C.byref(self.shm_info),width,height)
        if not self.image:
            self.shm_info=None
            return False
        size=self.image.contents.bytes_per_line*height
        self.shm_info.shmid=self.sys.shmget(0,size,0o1000|0o600)
        if self.shm_info.shmid<0:
            self._release_image()
            return False
        address=self.sys.shmat(self.shm_info.shmid,None,0)
        if address==C.c_void_p(-1).value or address is None:
            self._release_image()
            return False
        self.shm_address=address
        self.shm_info.shmaddr=address
        self.image.contents.data=address
        errors=[]
        callback_type=C.CFUNCTYPE(C.c_int,C.c_void_p,C.c_void_p)
        @callback_type
        def error_handler(display,error):
            errors.append(True)
            return 0
        previous=self.lib.XSetErrorHandler(C.cast(error_handler,C.c_void_p))
        try:
            attached=self.ext.XShmAttach(self.display,C.byref(self.shm_info))
            self.lib.XSync(self.display,0)
        finally:
            self.lib.XSetErrorHandler(previous)
        if not attached or errors:
            self._release_image()
            return False
        self.shm_attached=True
        # Kernel cleanup also works if the GUI crashes or the power is lost.
        self.sys.shmctl(self.shm_info.shmid,0,None)
        raw=(C.c_ubyte*size).from_address(address)
        self.pixels=np.ctypeslib.as_array(raw).reshape(height,self.image.contents.bytes_per_line//4,4)[:,:width]
        return True

    def draw(self, image, size, boxes, color):
        start=time.perf_counter()
        width,height=size
        if width<1 or height<1:
            return
        if self.size!=size:
            self._release_image()
            if not self._shared_image(width,height):
                self.image=self.lib.XCreateImage(self.display,self.visual,self.depth,2,0,None,
                                                 width,height,32,width*4)
            if not self.image:
                raise RuntimeError('Não foi possível criar o buffer X11')
            fields=self.image.contents
            if (fields.byte_order!=0 or fields.bits_per_pixel!=32 or
                (fields.red_mask,fields.green_mask,fields.blue_mask)!=(0xff0000,0xff00,0xff)):
                self._release_image()
                raise RuntimeError('Formato de pixels X11 incompatível')
            self.size=size
        rgb=np.asarray(image.convert('RGB'))
        interpolation=cv2.INTER_NEAREST if width>image.width else cv2.INTER_AREA
        resized=cv2.resize(rgb,(width,height),interpolation=interpolation)
        pixels=cv2.cvtColor(resized,cv2.COLOR_RGB2BGRA,dst=self.pixels if self.shm_attached else None)
        converted=time.perf_counter()
        red,green,blue=(int(color[i:i+2],16) for i in (1,3,5))
        for x,y,w,h in boxes:
            a=(max(0,int(x*width)),max(0,int(y*height)))
            b=(min(width-1,int((x+w)*width)),min(height-1,int((y+h)*height)))
            cv2.rectangle(pixels,a,b,(blue,green,red,255),3)
        self.pixels=pixels
        self.image.contents.data=pixels.ctypes.data
        if self.shm_attached:
            self.ext.XShmPutImage(self.display,self.window,self.gc,self.image,0,0,0,0,width,height,0)
            self.lib.XSync(self.display,0)
        else:
            self.lib.XPutImage(self.display,self.window,self.gc,self.image,0,0,0,0,width,height)
        copied=time.perf_counter()
        self.lib.XFlush(self.display)
        self.timings={'resize_convert_ms':(converted-start)*1000,
                      'xput_ms':(copied-converted)*1000,
                      'flush_ms':(time.perf_counter()-copied)*1000,
                      'shared_memory':self.shm_attached}

    def _release_image(self):
        if self.shm_attached:
            self.ext.XShmDetach(self.display,C.byref(self.shm_info))
            self.lib.XSync(self.display,0)
            self.shm_attached=False
        if self.shm_address is not None:
            self.sys.shmdt(self.shm_address)
            self.shm_address=None
        if self.shm_info is not None and self.shm_info.shmid>=0:
            self.sys.shmctl(self.shm_info.shmid,0,None)
        if self.image is not None:
            # NumPy owns pixels. XDestroyImage must only free the XImage header.
            self.image.contents.data=None
            self.lib.XDestroyImage(self.image)
            self.image=None
        self.shm_info=None
        self.size=None
        self.pixels=None

    def close(self):
        self._release_image()
        if self.display:
            if self.gc:
                self.lib.XFreeGC(self.display,self.gc)
                self.gc=None
            self.lib.XCloseDisplay(self.display)
            self.display=None
