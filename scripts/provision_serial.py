"""Generate a unique private V2 key and matching local firmware header."""
import argparse
import os
from pathlib import Path
import secrets


def write_private(path, data):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as file:
        file.write(data)


def provision(key_path, header_path):
    key_path, header_path = Path(key_path), Path(header_path)
    if key_path.exists() or header_path.exists():
        raise FileExistsError("Chave/header já existe. Não sobrescreva sem rotação planejada.")
    key = secrets.token_bytes(32)
    header = ("#pragma once\n#include <stdint.h>\n"
              "const uint8_t LOCK_KEY[32] = {" +
              ", ".join("0x%02x" % b for b in key) + "};\n").encode()
    write_private(key_path, key)
    try:
        write_private(header_path, header)
    except Exception:
        key_path.unlink()
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("key", type=Path)
    parser.add_argument("header", type=Path)
    args = parser.parse_args()
    provision(args.key, args.header)
    print("Chave e cabeçalho criados localmente. Não compartilhe nem versionar.")
