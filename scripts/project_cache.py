"""Lista bytecode regenerável do projeto; só remove com --apply explícito."""
import argparse
import json
from pathlib import Path


def candidates(root):
    root = root.resolve()
    result = []
    for name in ('.venv','lockapp','scripts','tests'):
        for path in (root/name).rglob('*.pyc'):
            if any(part.lower() in ('backup','backups','.backups','data','instance')
                   for part in path.relative_to(root).parts):
                continue
            if path.parent.name == '__pycache__' and path.is_file() and not path.is_symlink():
                if root in path.resolve().parents:
                    result.append(path)
    return sorted(result)


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--manifest',type=Path)
    args=parser.parse_args()
    root=Path(__file__).resolve().parent.parent
    files=candidates(root)
    plan={'files':[str(p.relative_to(root)) for p in files],
          'allocated_bytes':sum(p.stat().st_blocks*512 for p in files),
          'apparent_bytes':sum(p.stat().st_size for p in files)}
    if args.manifest:
        args.manifest.write_text(json.dumps(plan,indent=2)+'\n')
    print(f"Bytecode regenerável: {len(files)} arquivos; {plan['allocated_bytes']} bytes alocados.")
    if not args.apply:
        print('Nenhum arquivo removido. Use --manifest para revisar a lista; --apply para aplicar.')
    else:
        for path in files:
            path.unlink()
        print('Removidos somente os arquivos .pyc listados; diretórios e demais arquivos preservados.')
