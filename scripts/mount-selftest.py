"""Checks that a mounted share does everything the backend needs from /data.

Runs inside the backend image, as a Container Apps job started by
azure-pipelines-mount-test.yml. It calls the app's own stores, so the file
operations (temp file + rename, overwrite, list, delete) are the real ones.

SELFTEST_MODE=write   store test data and leave it on the share
SELFTEST_MODE=verify  a new container reads that data back, then deletes it
SELFTEST_RUN          id of this run, so data of an older run can't pass
"""

import os
import threading
import time

ROOT = os.environ["SELFTEST_ROOT"]
MODE = os.environ["SELFTEST_MODE"]
RUN = os.environ["SELFTEST_RUN"]

# The stores read their paths on import.
os.environ["DOCS_PATH"] = f"{ROOT}/docs"
os.environ["DOSSIERS_PATH"] = f"{ROOT}/dossiers"

import docstore  # noqa: E402
import dossierstore  # noqa: E402

USER, SESSION, DOC, DOSSIER = "selftest-user", "selftest-session", "selftest-doc", "selftest-dossier"
BLOB = f"{ROOT}/collab/selftest.ybin"
DATA = RUN.encode() + bytes(range(256)) * 8192  # about 2 MB


def check(ok: bool, what: str) -> None:
    print(f"{'OK  ' if ok else 'FAIL'} {what}", flush=True)
    if not ok:
        raise SystemExit(1)


def write_blob() -> None:
    os.makedirs(os.path.dirname(BLOB), exist_ok=True)
    with open(BLOB + ".tmp", "wb") as f:
        f.write(DATA)
    os.replace(BLOB + ".tmp", BLOB)


def save_dossier(n: int) -> None:
    dossierstore.save_dossier({"id": DOSSIER, "name": f"{RUN} é {n}", "forms": {}, "grants": []})


def concurrent_saves() -> list[Exception]:
    """Two collaborators saving the same dossier at the same time."""
    errors: list[Exception] = []

    def work() -> None:
        try:
            for n in range(10):
                save_dossier(n)
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=work) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return errors


def write() -> None:
    start = time.monotonic()
    save_dossier(0)
    save_dossier(1)
    check(True, "dossier saved and overwritten")
    errors = concurrent_saves()
    check(not errors, f"concurrent dossier saves {errors or ''}")
    docstore.save_document(
        user_sub=USER, session_id=SESSION, doc_id=DOC, name="selftest.md",
        content=RUN, ontology={}, chunk_count=1, uploaded_at=1,
    )
    write_blob()
    check(True, "document and 2 MB binary saved")
    read_back()
    print(f"took {time.monotonic() - start:.1f}s", flush=True)


def read_back() -> None:
    dossier = dossierstore.load_dossier(DOSSIER)
    check(bool(dossier) and dossier["name"].startswith(f"{RUN} é"), "dossier read back")
    docs = docstore.list_documents(USER, SESSION)
    check(len(docs) == 1 and docs[0]["content"] == RUN, "document listed and read back")
    with open(BLOB, "rb") as f:
        check(f.read() == DATA, "binary identical")


def verify() -> None:
    read_back()
    check(dossierstore.delete_dossier(DOSSIER), "dossier deleted")
    check(docstore.delete_document(USER, DOC), "document deleted")
    os.remove(BLOB)
    check(not os.path.exists(BLOB), "binary deleted")
    check(not os.listdir(f"{ROOT}/dossiers"), "no temp files left behind")


# Without the mount this would write to the container's own disk and prove nothing.
check(os.path.ismount(ROOT), f"{ROOT} is a mount")
{"write": write, "verify": verify}[MODE]()
print(f"SELFTEST {MODE} PASSED", flush=True)
