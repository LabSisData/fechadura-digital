"""Interface gráfica nativa. A câmera e a autorização pertencem ao serviço local."""
import base64
import fcntl
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import logging
import os
from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from PIL import Image, ImageTk

from .terminal import request
from .performance import UiMetrics

BG = '#101827'
CARD = '#1c293c'
TEXT = '#f0f4fa'
MUTED = '#a8bbd1'
BLUE = '#55b7ff'
GREEN = '#46de9c'
RED = '#ff7777'
AMBER = '#ffd27b'


def status_style(text):
    lower = text.lower()
    if any(word in lower for word in ('não autorizado', 'não cadastrado', 'sem autorização',
                                      'negado', 'recusado', 'fraude', 'falha', 'bloqueado')):
        return RED
    if any(word in lower for word in ('acesso permitido', 'acesso autorizado',
                                      'acesso já liberado', 'cadastro concluído')):
        return GREEN
    if any(word in lower for word in ('aproxime', 'iluminação', 'uma pessoa', 'pequeno')):
        return AMBER
    return BLUE


def external_message(state, health):
    if health.get('camera_state') != 'active':
        return 'Câmera indisponível'
    text = state.get('status', '').lower()
    if 'aproxime' in text or 'pequeno' in text:
        return 'Aproxime o rosto'
    denied = ('não autorizado', 'não cadastrado', 'sem autorização', 'negado',
              'recusado', 'fraude', 'falha', 'bloqueado', 'indisponível')
    if any(word in text for word in denied):
        return 'Acesso recusado'
    if health.get('relay_mode') == 'arduino-physical' and health.get('arduino_state') != 'connected':
        return 'Acesso recusado'
    if any(word in text for word in ('acesso permitido', 'acesso autorizado', 'acesso já liberado')):
        return 'Acesso autorizado'
    return 'Olhe para a câmera'


class LockWindow:
    def __init__(self, root, folder, fullscreen=True):
        self.root, self.folder = root, folder
        root.report_callback_exception = self.callback_error
        self.password = None
        self.last_admin = 0
        self.closed = threading.Event()
        self.messages = queue.Queue()
        self.frames = queue.Queue(maxsize=1)
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='gui-admin')
        self.image = None
        self.photo = None
        self.canvas_image = None
        self.canvas_message = None
        self.boxes = []
        self.last_frame = 0
        self.last_packet = 0
        self.last_sequence = None
        self.ui_metrics = UiMetrics(folder)
        self.success_until = 0
        self.enrollment_dialog = None
        self.enrollment_active = False
        root.title('Fechadura Digital — LabSisData')
        root.configure(bg=BG)
        root.geometry('1100x740')
        root.minsize(800, 480)
        root.attributes('-fullscreen', fullscreen)
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.option_add('*Font', 'DejaVuSans 11')
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('TProgressbar', troughcolor=BG, background=GREEN)
        style.configure('Treeview', background=CARD, foreground=TEXT, fieldbackground=CARD, rowheight=32)
        style.configure('Treeview.Heading', background=BG, foreground=TEXT)
        self.admin_window = None
        self.admin_dialogs = []
        self.admin_summary = None
        self.auth_pending = False
        self.auth_generation = 0
        self.enroll_window = None
        self.enroll_canvas = None
        self.enroll_photo = None
        self.enroll_image_item = None
        self.enroll_hint = None
        self.progress = None
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(root, bg='#080e18', highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky='nsew')
        self.video_surface = None
        self.video_geometry = None
        self.native_video = None
        if os.getenv('DISPLAY') and os.getenv('LOCK_GUI_RENDERER','x11') == 'x11':
            try:
                from .x11_video import X11Video
                self.video_surface=tk.Frame(self.canvas,bg='#080e18',borderwidth=0)
                self.native_video=X11Video(self.video_surface)
                self.video_surface.bind('<Expose>',lambda _:self.draw())
                root.bind('<Destroy>',self.destroyed,add='+')
            except (OSError,RuntimeError,AttributeError,tk.TclError):
                logging.getLogger(__name__).info('Apresentação compatível com Tk ativada')
                self.native_video=None
        self.canvas.bind('<Configure>', lambda _: self.draw())
        footer = tk.Frame(root, bg=BG)
        footer.grid(row=1, column=0, sticky='ew')
        self.status = tk.Label(footer, text='Olhe para a câmera', bg=BG, fg=BLUE,
                               font=('DejaVu Sans', 24, 'bold'), wraplength=1200)
        self.status.pack(fill='x', pady=12)
        self.public_status_value=('Olhe para a câmera',BLUE)
        root.bind_all('<F8>', lambda event: self.shortcut('restart-camera'))
        root.bind_all('<F9>', lambda event: self.shortcut('enroll'))
        root.bind_all('<F10>', lambda event: self.shortcut('admin'))
        threading.Thread(target=self.poll, daemon=True, name='gui-preview').start()
        root.after(33, self.tick)

    def button(self, parent, text, command):
        return tk.Button(parent, text=text, command=command, bg='#2b4260', fg=TEXT,
                         activebackground='#395d85', activeforeground=TEXT, relief='flat',
                         cursor='hand2', padx=12, pady=10, takefocus=True)

    def poll(self):
        while not self.closed.is_set():
            started = time.monotonic()
            try:
                packet = request(self.folder, 'view', after_sequence=self.last_sequence)
            except (RuntimeError, ValueError):
                packet = None
            try:
                self.frames.get_nowait()
            except queue.Empty:
                pass
            self.frames.put(packet)
            self.closed.wait(max(0, .05-(time.monotonic()-started)))

    def rpc(self, action, callback=None, **values):
        password = self.password
        future = self.executor.submit(request, self.folder, action, password, **values)
        def done(result):
            try:
                value = result.result()
                def apply(value):
                    if callback and password is not None and self.password == password:
                        callback(value)
                self.messages.put((apply if callback else None, value, None))
            except Exception as exc:
                self.messages.put((None, None, str(exc)))
        future.add_done_callback(done)

    def ensure_admin(self, action, force=False):
        if not force and self.password and time.monotonic() - self.last_admin < 900:
            self.last_admin = time.monotonic()
            action()
            return
        if self.auth_pending:
            return
        self.auth_pending = True
        self.auth_generation += 1
        generation = self.auth_generation
        password = simpledialog.askstring('Administração', 'Senha administrativa da fechadura:',
                                          show='•', parent=self.root)
        if password is None:
            self.auth_pending = False
            return
        def logged(_):
            if generation != self.auth_generation or self.closed.is_set():
                return
            self.password = password
            self.last_admin = time.monotonic()
            self.auth_pending = False
            action()
        future = self.executor.submit(request, self.folder, 'login', password)
        def done(result):
            try:
                self.messages.put((logged, result.result(), None))
            except Exception as exc:
                self.messages.put((None, None, str(exc)))
        future.add_done_callback(done)

    def login_toggle(self):
        if self.password:
            if self.enrollment_active:
                self.rpc('cancel-enroll')
            self.password = None
            self.auth_generation += 1
            self.close_admin_windows()
        else:
            self.ensure_admin(lambda: None)

    def tick(self):
        if self.closed.is_set():
            return
        try:
            while True:
                callback, value, error = self.messages.get_nowait()
                if error:
                    authentication_error = self.auth_pending or self.password is None
                    self.auth_pending = False
                    text = 'Não foi possível autenticar. Confira a senha ou tente novamente.' if authentication_error else error
                    messagebox.showerror('Não foi possível concluir', text, parent=self.root)
                elif callback:
                    callback(value)
                if self.closed.is_set():
                    return
        except queue.Empty:
            pass
        if self.closed.is_set():
            return
        try:
            packet = self.frames.get_nowait()
            if packet is not None:
                self.last_packet = time.monotonic()
                self.present(packet)
        except queue.Empty:
            pass
        now = time.monotonic()
        if now - self.last_frame > 1.5:
            self.image, self.boxes = None, []
            self.draw()
            self.public_status('Câmera indisponível',AMBER)
        if now - self.last_packet > 3:
            self.public_status('Câmera indisponível',AMBER)
        if self.password and not self.enrollment_active and now - self.last_admin >= 900:
            self.password = None
            self.auth_generation += 1
            self.close_admin_windows()
        self.root.after(60, self.tick)

    def present(self, packet):
        state, feed, health = packet['state'], packet['feed'], packet['health']
        now = time.monotonic()
        text = external_message(state, health)
        color = status_style(text)
        if color == GREEN:
            self.success_until = now + 2.5
            self.public_status(text,color)
        elif now >= self.success_until or color == RED or text == 'Câmera indisponível':
            self.public_status(text,color)
        self.enrollment_active = state.get('enrollment_state') == 'active'
        if self.enroll_window is not None and self.enroll_window.winfo_exists():
            current, total = state.get('enrollment') or 0, state.get('enrollment_total', 5)
            if state.get('enrollment_state') == 'success':
                current = total
            self.progress.configure(maximum=total, value=current)
            self.enrollment_dialog.configure(text=f'{current}/{total} amostras')
            self.enroll_hint.configure(text=state.get('enrollment_result') or 'Informe o nome e autorize o cadastro.')
        if self.admin_summary is not None and self.admin_summary.winfo_exists():
            self.admin_summary.configure(text=f"Pessoas autorizadas: {health.get('enabled_people', 0)}")
        if feed.get('unchanged'):
            return
        fresh = 0 <= now - feed.get('captured', now) <= 1.2
        if not feed.get('image') or not fresh:
            self.image, self.boxes = None, []
            self.draw()
        elif feed.get('sequence') != self.last_sequence:
            try:
                image = Image.open(BytesIO(base64.b64decode(feed['image'])))
                image.load()
                self.image, self.boxes = image, feed.get('boxes', [])
                self.last_sequence = feed['sequence']
                self.last_frame = now
                self.draw(status_style(feed.get('state', {}).get('status', text)))
                self.ui_metrics.record(feed.get('captured', now), (time.monotonic()-now)*1000,
                    getattr(self.native_video,'timings',None))
            except (OSError, ValueError):
                self.image, self.boxes = None, []

    def public_status(self,text,color):
        if self.public_status_value!=(text,color):
            self.status.configure(text=text,fg=color)
            self.public_status_value=(text,color)

    def draw(self, color=BLUE):
        width, height = max(1, self.canvas.winfo_width()), max(1, self.canvas.winfo_height())
        if self.native_video is None:
            self.canvas.delete('face')
        if self.image is None:
            if self.video_surface is not None and self.video_geometry is not None:
                self.video_surface.place_forget()
                self.video_geometry=None
            if self.canvas_image is not None:
                self.canvas.itemconfigure(self.canvas_image, state='hidden')
            if self.enroll_canvas is not None and self.enroll_canvas.winfo_exists():
                self.enroll_canvas.itemconfigure('all', state='hidden')
                self.enroll_hint.configure(text='Câmera indisponível')
            return
        ratio = min(width / self.image.width, height / self.image.height)
        target = max(1, int(self.image.width*ratio)), max(1, int(self.image.height*ratio))
        if self.native_video is not None:
            x,y=(width-target[0])//2,(height-target[1])//2
            geometry=(x,y,*target)
            if self.video_geometry!=geometry:
                self.video_surface.place(x=x,y=y,width=target[0],height=target[1])
                self.video_geometry=geometry
            self.native_video.draw(self.image,target,self.boxes,color)
            self.draw_enrollment()
            return
        resized = self.image.resize(target, Image.Resampling.BILINEAR)
        if self.photo is None or (self.photo.width(), self.photo.height()) != target:
            self.photo = ImageTk.PhotoImage(resized, master=self.root)
        else:
            self.photo.paste(resized)
        x, y = (width-target[0])/2, (height-target[1])/2
        if self.canvas_image is None:
            self.canvas_image = self.canvas.create_image(x, y, image=self.photo, anchor='nw')
        else:
            self.canvas.itemconfigure(self.canvas_image, image=self.photo, state='normal')
            self.canvas.coords(self.canvas_image, x, y)
        for bx, by, bw, bh in self.boxes:
            x1, y1 = x + max(0, bx)*target[0], y + max(0, by)*target[1]
            x2, y2 = x + min(1, bx+bw)*target[0], y + min(1, by+bh)*target[1]
            self.canvas.create_rectangle(x1, y1, x2, y2, outline=color, width=3, tags='face')
        self.draw_enrollment()


    def dialog(self, title):
        window = tk.Toplevel(self.root, bg=BG)
        window.title(title)
        window.transient(self.root)
        window.geometry('700x440')
        self.admin_dialogs.append(window)
        return window

    def shortcut(self, action):
        commands = {'restart-camera': lambda: self.rpc('restart-camera'),
                    'enroll': self.start_enroll, 'admin': self.admin_panel}
        self.ensure_admin(commands[action], force=True)
        return 'break'

    def close_admin_windows(self):
        for window in self.admin_dialogs:
            try:
                if window.winfo_exists():
                    window.destroy()
            except tk.TclError:
                pass
        self.admin_dialogs.clear()
        self.admin_window = self.enroll_window = self.enroll_canvas = None
        self.admin_summary = None

    def admin_panel(self):
        if self.admin_window is not None and self.admin_window.winfo_exists():
            self.admin_window.lift()
            return
        window = self.dialog('Administração da fechadura')
        self.admin_window = window
        window.geometry('580x570')
        tk.Label(window, text='Administração', fg=TEXT, bg=BG,
                 font=('DejaVu Sans', 20, 'bold')).pack(pady=20)
        self.admin_summary = tk.Label(window, text='', fg=MUTED, bg=BG)
        self.admin_summary.pack(pady=5)
        for label, fn in [('Cadastrar pessoa (F9)', self.start_enroll),
                          ('Pessoas e permissões', self.people), ('Câmera e reconhecimento', self.settings),
                          ('Histórico', self.history), ('Diagnósticos', self.diagnostics),
                          ('Alterar senha', self.change_password), ('Sair da administração', self.login_toggle)]:
            self.button(window, label, fn).pack(fill='x', padx=30, pady=5)
        window.protocol('WM_DELETE_WINDOW', self.login_toggle)

    def diagnostics(self):
        def display(data):
            import json
            try:
                data['interface']=json.loads(self.ui_metrics.path.read_text())
            except (OSError,ValueError):
                pass
            window = self.dialog('Diagnósticos')
            text = tk.Text(window, bg=CARD, fg=TEXT, font=('DejaVu Sans', 11))
            text.pack(fill='both', expand=True, padx=12, pady=12)
            text.insert('1.0', json.dumps(data, ensure_ascii=False, indent=2))
            text.configure(state='disabled')
        self.rpc('diagnostics', display)

    def start_enroll(self):
        if self.enroll_window is not None and self.enroll_window.winfo_exists():
            self.enroll_window.lift()
            return
        window = self.dialog('Cadastro visual')
        self.enroll_window = window
        window.geometry('760x680')
        self.enroll_photo = None
        self.enroll_image_item = None
        self.enroll_canvas = tk.Canvas(window, bg='#080e18', height=350, highlightthickness=0)
        self.enroll_canvas.pack(fill='both', expand=True, padx=15, pady=(15,5))
        form = tk.Frame(window, bg=BG)
        form.pack(fill='x', padx=15, pady=8)
        tk.Label(form, text='Nome:', bg=BG, fg=TEXT).pack(side='left')
        name = tk.Entry(form)
        self.enroll_name = name
        name.pack(side='left', fill='x', expand=True, padx=10)
        consent = tk.BooleanVar(value=False)
        self.enroll_consent = consent
        tk.Checkbutton(window, text='A pessoa autoriza o cadastro da biometria facial',
                       variable=consent, bg=BG, fg=TEXT, selectcolor=CARD).pack(pady=5)
        self.enrollment_dialog = tk.Label(window, text='0 amostras', bg=BG, fg=BLUE)
        self.enrollment_dialog.pack(pady=4)
        self.progress = ttk.Progressbar(window, mode='determinate')
        self.progress.pack(fill='x', padx=20, pady=5)
        self.enroll_hint = tk.Label(window, text='Informe o nome e autorize o cadastro.',
                                    bg=BG, fg=TEXT, wraplength=700)
        self.enroll_hint.pack(pady=6)
        controls = tk.Frame(window, bg=BG)
        controls.pack(pady=10)
        def begin():
            if not consent.get():
                messagebox.showerror('Consentimento', 'Confirme o consentimento da pessoa.', parent=window)
                return
            def begun(_):
                self.enrollment_active = True
                self.enroll_hint.configure(text='Olhe para a câmera e mova levemente o rosto.')
            self.rpc('enroll', begun, name=name.get().strip(), consent=True)
        self.enroll_start = self.button(controls, 'Iniciar cadastro', begin)
        self.enroll_start.pack(side='left', padx=6)
        self.button(controls, 'Cancelar cadastro', lambda: self.rpc('cancel-enroll')).pack(side='left', padx=6)
        def close():
            if self.enrollment_active:
                self.rpc('cancel-enroll')
            self.enroll_window = self.enroll_canvas = None
            window.destroy()
        window.protocol('WM_DELETE_WINDOW', close)
        self.draw_enrollment()

    def draw_enrollment(self):
        canvas = self.enroll_canvas
        if canvas is None or not canvas.winfo_exists() or self.image is None:
            return
        width, height = max(1, canvas.winfo_width()), max(1, canvas.winfo_height())
        ratio = min(width/self.image.width, height/self.image.height, 512/self.image.width)
        size = max(1, int(self.image.width*ratio)), max(1, int(self.image.height*ratio))
        image = self.image.resize(size, Image.Resampling.BILINEAR)
        if self.enroll_photo is None or (self.enroll_photo.width(),self.enroll_photo.height()) != size:
            self.enroll_photo = ImageTk.PhotoImage(image, master=self.root)
        else:
            self.enroll_photo.paste(image)
        x,y = (width-size[0])/2,(height-size[1])/2
        if self.enroll_image_item is None:
            self.enroll_image_item = canvas.create_image(x,y,image=self.enroll_photo,anchor='nw')
        else:
            canvas.itemconfigure(self.enroll_image_item,image=self.enroll_photo,state='normal')
            canvas.coords(self.enroll_image_item,x,y)
        canvas.delete('face')
        for bx,by,bw,bh in self.boxes:
            canvas.create_rectangle(x+max(0,bx)*size[0],y+max(0,by)*size[1],
                                    x+min(1,bx+bw)*size[0],y+min(1,by+bh)*size[1],
                                    outline=BLUE,width=2,tags='face')

    def people(self):
        window = self.dialog('Pessoas cadastradas')
        table = ttk.Treeview(window, columns=('name', 'enabled'), show='headings')
        table.heading('name', text='Nome')
        table.heading('enabled', text='Acesso autorizado')
        table.pack(fill='both', expand=True, padx=15, pady=15)
        def populate(rows):
            if not window.winfo_exists():
                return
            table.delete(*table.get_children())
            for row in rows:
                table.insert('', 'end', iid=row['id'], values=(row['name'], 'Sim' if row['enabled'] else 'Não'))
        def refresh(_=None):
            self.rpc('people', populate)
        def change(action):
            selected = table.selection()
            if not selected:
                return
            if action == 'delete' and not messagebox.askyesno('Excluir pessoa',
                    'Excluir o cadastro e a biometria desta pessoa?', parent=window):
                return
            self.rpc(action, refresh, id=selected[0], confirm=action == 'delete')
        buttons = tk.Frame(window, bg=BG)
        buttons.pack(pady=(0, 15))
        for label, action in [('Autorizar', 'enable'), ('Bloquear', 'disable'), ('Excluir', 'delete')]:
            self.button(buttons, label, lambda a=action: change(a)).pack(side='left', padx=5)
        refresh()

    def settings(self):
        def display(settings):
            window = self.dialog('Configurações')
            window.geometry('700x560')
            entries = {}
            fields = [('camera', 'width', 'Largura da imagem'), ('camera', 'height', 'Altura da imagem'),
                      ('camera', 'fps', 'Quadros por segundo'), ('access', 'min_score', 'Similaridade mínima'),
                      ('access', 'confirm_frames', 'Confirmações necessárias'),
                      ('access', 'pulse_seconds', 'Duração do pulso (segundos)')]
            for row, (group, key, label) in enumerate(fields):
                tk.Label(window, text=label, fg=TEXT, bg=BG).grid(row=row, column=0, padx=20, pady=9, sticky='w')
                entry = tk.Entry(window)
                entry.insert(0, str(settings[group][key]))
                entry.grid(row=row, column=1, padx=20, pady=9)
                entries[group, key] = entry
            flip = tk.BooleanVar(value=settings['camera']['flip'])
            tk.Checkbutton(window, text='Espelhar imagem', variable=flip, bg=BG, fg=TEXT,
                           selectcolor=CARD).grid(row=6, column=0, padx=20, pady=8)
            def save():
                camera = dict(settings['camera'])
                access = dict(settings['access'])
                for (group, key), entry in entries.items():
                    (camera if group == 'camera' else access)[key] = entry.get()
                camera['flip'] = flip.get()
                # Each command is independently validated by the recognition service.
                def saved(_):
                    self.rpc('camera', lambda _: messagebox.showinfo('Configurações',
                              'Configurações salvas.', parent=window), values=camera)
                self.rpc('access', saved, values=access)
            self.button(window, 'Salvar configurações', save).grid(row=7, column=0, padx=20, pady=15)
            self.button(window, 'Trocar senha', self.change_password).grid(row=7, column=1, padx=20, pady=15)
        self.rpc('settings', display)

    def change_password(self):
        new = simpledialog.askstring('Trocar senha', 'Nova senha administrativa:', show='•', parent=self.root)
        if not new:
            return
        confirm = simpledialog.askstring('Trocar senha', 'Repita a nova senha:', show='•', parent=self.root)
        if new != confirm:
            messagebox.showerror('Trocar senha', 'As senhas são diferentes.', parent=self.root)
            return
        def changed(_):
            self.password = new
            messagebox.showinfo('Trocar senha', 'Senha alterada.', parent=self.root)
        self.rpc('password', changed, new_password=new)

    def history(self):
        window = self.dialog('Histórico de acesso')
        table = ttk.Treeview(window, columns=('time', 'event'), show='headings')
        table.heading('time', text='Data e hora')
        table.heading('event', text='Evento')
        table.pack(fill='both', expand=True, padx=15, pady=15)
        from .audit_labels import AUDIT_LABELS
        page = [1]
        def populate(result):
            if not window.winfo_exists():
                return
            table.delete(*table.get_children())
            page[0] = result['page']
            for row in result['rows']:
                table.insert('', 'end', values=(time.strftime('%d/%m %H:%M:%S', time.localtime(row['at'])),
                                               AUDIT_LABELS.get(row['event'], row['event'])))
        def move(delta):
            self.rpc('history', populate, page=max(1, page[0]+delta))
        footer = tk.Frame(window, bg=BG)
        footer.pack(pady=10)
        self.button(footer, 'Anterior', lambda: move(-1)).pack(side='left', padx=8)
        self.button(footer, 'Próxima', lambda: move(1)).pack(side='left', padx=8)
        move(0)

    def close(self):
        if not self.password:
            self.ensure_admin(self.close)
            return
        if not messagebox.askyesno('Encerrar interface',
                                  'Fechar esta janela? O reconhecimento continuará funcionando.', parent=self.root):
            return
        if self.enrollment_active:
            self.rpc('cancel-enroll')
        self.closed.set()
        self.executor.shutdown(wait=False, cancel_futures=True)
        self.root.destroy()

    def callback_error(self, kind, value, traceback):
        logging.getLogger(__name__).error('Falha na interface gráfica', exc_info=(kind, value, traceback))
        # The launcher recovers the UI independently from the recognition process.
        self.closed.set()
        self.executor.shutdown(wait=False, cancel_futures=True)
        self.root.destroy()

    def destroyed(self,event):
        if event.widget is self.root and self.native_video is not None:
            self.native_video.close()
            self.native_video=None


def main(folder, fullscreen=True):
    runtime = Path(os.getenv('XDG_RUNTIME_DIR', str(Path.home() / '.cache')))
    runtime.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (runtime / 'fechadura-gui.lock').open('w') as lock:
        os.chmod(lock.name, 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        root = tk.Tk()
        LockWindow(root, folder, fullscreen)
        root.mainloop()
