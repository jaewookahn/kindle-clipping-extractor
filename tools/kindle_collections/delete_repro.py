"""Reproduce/settle: does a catalog `delete` of a collection also remove its members' library entries?

Uses a throwaway document (never a real book). One telnet session, all steps:
  0. put /mnt/us/documents/zz-collection-test.txt, wait until the Kindle indexes it
  1. method A (what the app did): insert collection + member, then {"delete":{"uuid":C}}
  2. if the member entry vanished: re-index the dummy (scanner reScanFile)
     method B: insert + member, then members=[] , then delete
     method C: insert + member, then {"delete":{"type":"Collection","uuid":C}}
  3. re-index calibre-connect.mobi (entry lost in the earlier test)
  4. remove the dummy file
Prints a verdict line per method. Usage: python delete_repro.py
"""
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from kindle.ccat import Catalog  # noqa: E402
from kindle.device_shell import DeviceShell  # noqa: E402

DUMMY = "/mnt/us/documents/zz-collection-test.txt"
CC_DOC = "/mnt/us/documents/calibre-connect.mobi"


def entry(cat, loc):
    rows = cat.sql(f"SELECT p_uuid, p_cdeKey FROM Entries WHERE p_location='{loc}'")
    return rows[0] if rows else None


def wait_entry(cat, loc, secs=60):
    end = time.time() + secs
    while time.time() < end:
        e = entry(cat, loc)
        if e:
            return e
        time.sleep(3)
    return None


def rescan(sh, loc):
    sh.output(f"lipc-set-prop com.lab126.scanner reScanFile '{loc}'")


def make_collection(cat, member_uuid, name):
    c = str(uuid.uuid4())
    cat.change([{"insert": {"type": "Collection", "uuid": c, "lastAccess": int(time.time()),
                            "titles": [{"display": name}], "isVisibleInHome": True,
                            "isArchived": False, "collections": None}}])
    cat.change([{"update": {"type": "Collection", "uuid": c, "members": [member_uuid]}}])
    return c


def gone_collection(cat, c):
    return not cat.sql(f"SELECT p_uuid FROM Entries WHERE p_uuid='{c}'")


def main():
    with DeviceShell() as sh:
        cat = Catalog(sh)
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as fh:
            fh.write("컬렉션 삭제 시험용 임시 문서입니다. 곧 지워집니다.\n")
        sh.upload(Path(fh.name), DUMMY, "644")
        Path(fh.name).unlink()
        e = wait_entry(cat, DUMMY) or (rescan(sh, DUMMY), wait_entry(cat, DUMMY))[1]
        print("dummy indexed:", bool(e), e)
        if not e:
            print("ABORT: dummy not indexed")
            return
        before_cols = len(cat.sql("SELECT p_uuid FROM Entries WHERE p_type='Collection'"))

        verdicts = {}
        # A: plain delete
        c = make_collection(cat, e[0], "zz 삭제시험 A")
        cat.change([{"delete": {"uuid": c}}])
        time.sleep(2)
        a_ok = entry(cat, DUMMY) is not None
        verdicts["A delete{uuid}"] = f"collection gone={gone_collection(cat, c)} member entry kept={a_ok}"
        if not a_ok:
            rescan(sh, DUMMY)
            e = wait_entry(cat, DUMMY)
            print("dummy re-indexed after A:", bool(e))
        # B: empty members first
        if e:
            c = make_collection(cat, e[0], "zz 삭제시험 B")
            cat.change([{"update": {"type": "Collection", "uuid": c, "members": []}}])
            cat.change([{"delete": {"uuid": c}}])
            time.sleep(2)
            b_ok = entry(cat, DUMMY) is not None
            verdicts["B empty-then-delete"] = f"collection gone={gone_collection(cat, c)} member entry kept={b_ok}"
            if not b_ok:
                rescan(sh, DUMMY)
                e = wait_entry(cat, DUMMY)
        # C: typed delete
        if e:
            c = make_collection(cat, e[0], "zz 삭제시험 C")
            cat.change([{"delete": {"type": "Collection", "uuid": c}}])
            time.sleep(2)
            c_ok = entry(cat, DUMMY) is not None
            verdicts["C delete{type,uuid}"] = f"collection gone={gone_collection(cat, c)} member entry kept={c_ok}"

        for k, v in verdicts.items():
            print("VERDICT", k, "->", v)
        after_cols = len(cat.sql("SELECT p_uuid FROM Entries WHERE p_type='Collection'"))
        print("collections before/after:", before_cols, after_cols)

        # restore the trigger document lost in the earlier test
        if entry(cat, CC_DOC) is None:
            rescan(sh, CC_DOC)
            print("calibre-connect re-indexed:", wait_entry(cat, CC_DOC))
        else:
            print("calibre-connect entry present:", entry(cat, CC_DOC))

        # cleanup dummy
        sh.output(f"rm -f '{DUMMY}'; rm -rf '/mnt/us/documents/zz-collection-test.sdr'")
        rescan(sh, DUMMY)
        time.sleep(3)
        print("dummy entry after cleanup:", entry(cat, DUMMY))


if __name__ == "__main__":
    main()
