"""Real multicast across processes on this host, not two-Mac verification."""
import multiprocessing as mp
import time
from lantalk.discovery import Discovery


def child(pipe, port):
    service = Discovery(name="integration-peer", port=port, interval=0.2, expiry=1.2)
    service.start()
    pipe.send(service.id)
    try:
        while True:
            if pipe.poll(0.1):
                command = pipe.recv()
                if command == "snapshot":
                    pipe.send(service.snapshot())
                elif command == "close":
                    break
    finally:
        service.close()
        pipe.close()


def wait_for(predicate, timeout=6):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError("Timed out waiting for real multicast event")


def run():
    port = 45455
    local = Discovery(name="integration-parent", port=port, interval=0.2, expiry=1.2)
    local.start()
    ctx = mp.get_context("spawn")
    parent, remote = ctx.Pipe()
    process = ctx.Process(target=child, args=(remote, port))
    process.start()
    try:
        assert parent.poll(6), "child startup timeout"
        child_id = parent.recv()
        wait_for(lambda: any(p["id"] == child_id for p in local.snapshot()["peers"]))
        def reverse_found():
            parent.send("snapshot")
            assert parent.poll(2)
            return any(p["id"] == local.id for p in parent.recv()["peers"])
        wait_for(reverse_found)
        print("PASS real multicast: separate processes discover each other")
        parent.send("close")
        process.join(4)
        assert process.exitcode == 0
        wait_for(lambda: not local.snapshot()["peers"])
        print("PASS graceful exit: peer removed")
        parent.close()
        parent, remote = ctx.Pipe()
        process = ctx.Process(target=child, args=(remote, port))
        process.start()
        assert parent.poll(6)
        child_id = parent.recv()
        wait_for(lambda: any(p["id"] == child_id for p in local.snapshot()["peers"]))
        process.terminate()
        process.join(4)
        wait_for(lambda: not local.snapshot()["peers"])
        print("PASS abrupt exit: peer expires without goodbye")
        local.close()
        local.start()
        wait_for(lambda: local.snapshot()["state"] == "검색 중")
        print("PASS search restart")
    finally:
        if process.is_alive():
            process.terminate()
        process.join(4)
        local.close()
        parent.close()


if __name__ == "__main__":
    run()
