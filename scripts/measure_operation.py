"""Amostra FPS entregue pela câmera, processamento e apresentação sem acionar relé."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import re
import time

from lockapp.local_config import load_local_config
from lockapp.performance import summary, ui_metrics_path
from lockapp.terminal import request


def disk(root):
    stat = os.statvfs(root)
    allocated = int(subprocess.check_output(['du', '-s', '-B1', str(root)]).split()[0])
    return {'project_allocated_bytes': allocated,
            'filesystem_available_bytes': stat.f_bavail*stat.f_frsize,
            'filesystem_used_bytes': (stat.f_blocks-stat.f_bfree)*stat.f_frsize}


def driver_snapshot(path):
    text=Path(path).read_text()
    values={k:int(v) for k,v in re.findall(r'^(frames|errors|empty):\s*(\d+)',text,re.MULTILINE)}
    values['at']=time.monotonic()
    return values


def measure(folder, root, seconds, capture_stats=None):
    samples = []
    ui_samples = []
    started = time.monotonic()
    driver_before=driver_snapshot(capture_stats) if capture_stats else None
    while time.monotonic()-started < seconds:
        sample = request(folder, 'status')
        sample['at'] = time.monotonic()
        samples.append(sample)
        try:
            ui = json.loads(ui_metrics_path(folder).read_text())
            if sample['at']-ui['at'] < 5:
                ui_samples.append(ui)
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(.5)
    keys = ('capture_fps', 'analysis_fps', 'analysis_ms', 'analysis_p95_ms',
            'detection_ms', 'identity_ms', 'decision_ms', 'capture_age_ms')
    metrics = {key: summary([s.get(key) for s in samples]) for key in keys}
    metrics['display_fps'] = summary([s.get('display_fps') for s in ui_samples])
    metrics['display_age_ms'] = summary([s['display_age_ms']['median'] for s in ui_samples if s.get('display_age_ms')])
    driver_after=driver_snapshot(capture_stats) if capture_stats else None
    driver=None
    if driver_before and driver_after and driver_after['frames']>=driver_before['frames']:
        driver={'frames':driver_after['frames']-driver_before['frames'],
                'seconds':driver_after['at']-driver_before['at'],
                'errors':driver_after.get('errors',0)-driver_before.get('errors',0)}
        metrics['driver_received_fps']=driver['frames']/driver['seconds']
    if (samples and 'capture_frames_total' in samples[0] and len(samples)>1
            and len({s.get('capture_session') for s in samples}) == 1):
        first,last=samples[0],samples[-1]
        metrics['capture_fps_counted'] = ((last['capture_frames_total']-first['capture_frames_total']) /
                                          (last['at']-first['at']))
    return {'duration_seconds': round(time.monotonic()-started, 2), 'samples': len(samples),
            'metrics': metrics, 'disk': disk(root), 'driver':driver,
            'notes': ['capture_fps conta quadros entregues pelo driver, não FPS solicitado.',
                      'display_fps conta novos quadros apresentados pela aplicação, não a frequência do monitor.',
                      'identity_ms/decision_ms são null se não houver rosto adequado durante a janela.']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds', type=int, default=30)
    parser.add_argument('--warmup',type=int,default=0)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--data-dir',type=Path)
    parser.add_argument('--runtime-dir',type=str)
    parser.add_argument('--capture-stats',type=Path,help='Estatísticas UVC do debugfs, somente leitura')
    args = parser.parse_args()
    load_local_config()
    if args.runtime_dir:
        os.environ['XDG_RUNTIME_DIR']=args.runtime_dir
    folder = str(args.data_dir) if args.data_dir else os.getenv('LOCK_DATA_DIR', str(Path.home()/'.local/share/fechadura-digital'))
    time.sleep(max(0,args.warmup))
    result = measure(folder, Path(__file__).resolve().parent.parent, args.seconds,args.capture_stats)
    args.output.write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result, indent=2))
