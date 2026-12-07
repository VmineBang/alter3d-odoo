"""One-way TCP door into the quarantined Odoo: listen, then relay each connection to one target.

Usage: quarantine_forward.py <listen_port> <target_host> <target_port>
The published port is bound to 127.0.0.1 on the host (compose.quarantine.yaml).
"""
import socket
import sys
import threading


def relay(src, dst, state_lock, remaining):
    aborted = False
    try:
        while True:
            chunk = src.recv(65536)
            if not chunk:
                try:
                    dst.shutdown(socket.SHUT_WR)
                except OSError:
                    pass
                break
            dst.sendall(chunk)
    except OSError:
        aborted = True
    finally:
        if aborted:
            for end in (src, dst):
                try:
                    end.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
        should_close = False
        with state_lock:
            remaining[0] -= 1
            if remaining[0] <= 0:
                should_close = True
        if should_close:
            for end in (src, dst):
                try:
                    end.close()
                except OSError:
                    pass


def main(listen_port, target_host, target_port):
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(('0.0.0.0', listen_port))
    server.listen(64)
    print(f'forwarding :{listen_port} -> {target_host}:{target_port}', flush=True)
    while True:
        client, _ = server.accept()
        try:
            upstream = socket.create_connection((target_host, target_port), timeout=10)
            upstream.settimeout(None)
        except OSError as exc:
            print(f'upstream unavailable: {type(exc).__name__}', flush=True)
            client.close()
            continue
        state_lock = threading.Lock()
        remaining = [2]
        threading.Thread(target=relay, args=(client, upstream, state_lock, remaining), daemon=True).start()
        threading.Thread(target=relay, args=(upstream, client, state_lock, remaining), daemon=True).start()


if __name__ == '__main__':
    main(int(sys.argv[1]), sys.argv[2], int(sys.argv[3]))
