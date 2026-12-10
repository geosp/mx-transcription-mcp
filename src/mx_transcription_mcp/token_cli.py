"""`mx-transcription-mcp-token`: make a token for the HTTP token file.

    mx-transcription-mcp-token --name laptop --scopes read,write

Prints the token once, to give to the client, and the entry to add to the token file, which
holds only the token's SHA-256.

Copied from mx-tts-mcp `src/mx_tts_mcp/token_cli.py` (fa2fd6c), with this server's scopes.
"""

from __future__ import annotations

import argparse
import json
import secrets
import sys

from .auth import SCOPES, hash_token


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mx-transcription-mcp-token", description=(__doc__ or "").split("\n")[0]
    )
    parser.add_argument("--name", required=True, help="Client name, shown in logs")
    parser.add_argument(
        "--scopes", required=True, help=f"Comma-separated scopes from: {', '.join(SCOPES)}"
    )
    args = parser.parse_args(argv)
    scopes = [s.strip() for s in args.scopes.split(",") if s.strip()]
    unknown = sorted(set(scopes) - set(SCOPES))
    if unknown or not scopes:
        parser.error(f"unknown scopes {unknown}; choose from {', '.join(SCOPES)}")
    token = secrets.token_urlsafe(32)
    entry = {"name": args.name, "sha256": hash_token(token), "scopes": scopes}
    print(f"Token (give it to the client; it isn't stored anywhere): {token}")
    print("Add this entry to the token file's list:")
    print(json.dumps(entry))
    return 0


if __name__ == "__main__":
    sys.exit(main())
