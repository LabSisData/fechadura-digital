"""Offline encrypted backup/restore; no camera or relay interaction."""
import argparse
from contextlib import closing
import base64
import getpass
import hashlib
import io
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import zipfile

from cryptography.fernet import Fernet

MAGIC = b"LSD-LOCK-BACKUP-1\n"
FILES = ("lock.sqlite3", "biometric.key")
MAX_BYTES = 64 * 1024 * 1024


def cipher(password, salt):
    if len(password) < 12:
        raise ValueError("Senha de backup: mínimo 12 caracteres")
    key = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return Fernet(base64.urlsafe_b64encode(key))


def validate_db(path):
    with closing(sqlite3.connect(path)) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Banco de dados corrompido")
        for table in ("meta", "persons", "audit"):
            db.execute("SELECT 1 FROM " + table + " LIMIT 1")


def backup(source, output, password):
    source, output = Path(source), Path(output)
    if output.exists():
        raise FileExistsError("O arquivo de backup já existe")
    for name in FILES:
        if not (source / name).is_file() or (source / name).is_symlink():
            raise ValueError("Arquivo de dados ausente ou inválido")
    Fernet((source / "biometric.key").read_bytes())
    with tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp) / "lock.sqlite3"
        with closing(sqlite3.connect((source / "lock.sqlite3").resolve().as_uri() + "?mode=ro", uri=True)) as db:
            with closing(sqlite3.connect(snapshot)) as copy:
                db.backup(copy)
        validate_db(snapshot)
        if snapshot.stat().st_size > MAX_BYTES:
            raise ValueError("Banco excede o limite de backup")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(snapshot, FILES[0])
            archive.write(source / FILES[1], FILES[1])
        salt = os.urandom(16)
        payload = MAGIC + salt + cipher(password, salt).encrypt(buffer.getvalue())
        fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)


def restore(archive_path, destination, password):
    archive_path, destination = Path(archive_path), Path(destination)
    if destination.exists():
        raise FileExistsError("Restaure somente em um diretório novo")
    if archive_path.stat().st_size > MAX_BYTES * 2:
        raise ValueError("Backup excede o limite")
    data = archive_path.read_bytes()
    if not data.startswith(MAGIC):
        raise ValueError("Formato de backup inválido")
    salt = data[len(MAGIC):len(MAGIC)+16]
    plain = cipher(password, salt).decrypt(data[len(MAGIC)+16:])
    with zipfile.ZipFile(io.BytesIO(plain)) as archive:
        if sorted(archive.namelist()) != sorted(FILES):
            raise ValueError("Arquivos inesperados")
        if sum(item.file_size for item in archive.infolist()) > MAX_BYTES:
            raise ValueError("Conteúdo excede o limite")
        destination.mkdir(mode=0o700)
        try:
            for name in FILES:
                fd = os.open(destination / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                with os.fdopen(fd, "wb") as out:
                    out.write(archive.read(name))
            Fernet((destination / "biometric.key").read_bytes())
            validate_db(destination / "lock.sqlite3")
        except Exception:
            shutil.rmtree(destination)
            raise
    # Deliberately omit the session key; old sessions must not survive restoration.


def main():
    parser = argparse.ArgumentParser(description="Backup criptografado da Fechadura Digital")
    parser.add_argument("command", choices=["backup", "restore"])
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    password = getpass.getpass("Senha do backup: ")
    if args.command == "backup":
        if password != getpass.getpass("Repita a senha: "):
            parser.error("Senhas diferentes")
        backup(args.source, args.destination, password)
    else:
        restore(args.source, args.destination, password)
    print("Operação concluída. Proteja a senha e o arquivo de backup.")


if __name__ == "__main__":
    main()
