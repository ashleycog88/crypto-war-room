import sys, socket
w = sys.argv[1]
if w == "tcp": socket.create_connection(("1.1.1.1", 80), timeout=3)
if w == "udp": socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"x", ("1.1.1.1", 53))
if w == "dns": socket.getaddrinfo("example.com", 80)
if w == "listen":
    x = socket.socket(); x.bind(("0.0.0.0", 8765)); x.listen()
if w == "unix": socket.socket(socket.AF_UNIX).connect("/run/x")
if w == "pair":
    import asyncio; asyncio.run(asyncio.sleep(0)); print("asyncio ok")
