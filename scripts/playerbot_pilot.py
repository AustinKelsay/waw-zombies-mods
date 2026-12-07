#!/usr/bin/env python3
"""Attach a route-informed pilot to a recorder's local reference socket."""
import argparse
import base64
import json
import os
import socket
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("socket")
    parser.add_argument("--model", required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    frame = commands.add_parser("frame")
    frame.add_argument("output", type=Path)
    action = commands.add_parser("action")
    action.add_argument("token")
    action.add_argument("action", type=json.loads)
    args = parser.parse_args()
    request = {"command": args.command, "model": args.model,
               "session_id": os.environ.get("CODEX_THREAD_ID") or os.environ.get("CODEX_SESSION_ID")}
    if args.command == "action":
        request.update(token=args.token, action=args.action)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(5)
        client.connect(args.socket)
        client.sendall(json.dumps(request).encode()+b"\n")
        result = json.loads(client.makefile("rb").readline())
    if "png" in result:
        args.output.write_bytes(base64.b64decode(result.pop("png")))
    print(json.dumps(result))
    return int("error" in result)


if __name__ == "__main__":
    raise SystemExit(main())
