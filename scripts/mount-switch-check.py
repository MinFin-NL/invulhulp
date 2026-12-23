"""Checks the identity-based /data mount before the backend moves to it.

Runs as a Container Apps job (azure-pipelines.yml) with the same share mounted
twice: OLD_ROOT with the storage key, NEW_ROOT with the managed identity.
Existing files were written through the key, so what matters is whether the
identity may read, replace and delete those, and the key the other way round
(for going back).

Real files are only read. Writes stay in a folder of this check's own, which is
removed afterwards. File names are never logged: they contain user ids.
"""

import os
import shutil
import time
import uuid

OLD, NEW = os.environ["OLD_ROOT"], os.environ["NEW_ROOT"]
FOLDER = f".mount-check-{uuid.uuid4().hex}"


def check(ok: bool, what: str) -> None:
    print(f"{'OK  ' if ok else 'FAIL'} {what}", flush=True)
    if not ok:
        raise SystemExit(1)


def raise_error(e: OSError) -> None:
    raise e  # os.walk skips unreadable folders by default


def files(root: str) -> set[str]:
    return {
        os.path.relpath(os.path.join(folder, name), root)
        for folder, _, names in os.walk(root, onerror=raise_error)
        for name in names
        if not name.endswith(".tmp")  # a save in progress
    }


def read(root: str, name: str) -> bytes | None:
    try:
        with open(os.path.join(root, name), "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None  # deleted by a user meanwhile, or missing: compared below


def differing(names: set[str]) -> set[str]:
    return {n for n in names if read(OLD, n) != read(NEW, n)}


def replace(root: str, name: str, data: bytes) -> None:
    """Save the way the backend does: temp file, then rename over the old one."""
    path = os.path.join(root, FOLDER, name)
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(path + ".tmp", path)


def check_real_files() -> None:
    names = files(OLD) | files(NEW)
    left = differing(names)
    for _ in range(3):  # users may be saving right now
        if not left:
            break
        time.sleep(5)
        left = differing(left)
    check(not left, f"{len(names)} existing files are the same through both mounts ({len(left)} differ)")


def check_handover(first: str, second: str, what: str) -> None:
    """`second` must be able to change and delete what `first` wrote."""
    os.makedirs(os.path.join(first, FOLDER, "sub"))
    try:
        for name in ("a", "sub/b"):
            replace(first, name, b"first")
            check(read(second, os.path.join(FOLDER, name)) == b"first", f"{what}: read")
            replace(second, name, b"second")
            with open(os.path.join(second, FOLDER, name), "ab") as f:
                f.write(b"+")
            check(read(second, os.path.join(FOLDER, name)) == b"second+", f"{what}: replace and append")
        shutil.rmtree(os.path.join(second, FOLDER))
        check(not os.path.exists(os.path.join(second, FOLDER)), f"{what}: delete")
    finally:
        shutil.rmtree(os.path.join(first, FOLDER), ignore_errors=True)


for root in (OLD, NEW):
    check(os.path.ismount(root), f"{root} is a mount")
check_real_files()
check_handover(OLD, NEW, "identity on files written with the key")
time.sleep(5)  # let the other mount's folder cache expire before reusing the name
check_handover(NEW, OLD, "key on files written with the identity")
print("MOUNT CHECK PASSED", flush=True)
