#!/usr/bin/env python3
"""Administer scoped local reviewer access. Secret output is always a new 0600 file."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys
import expert_desk as desk


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db",required=True,type=Path,help="Existing protected product SQLite database")
    commands=parser.add_subparsers(dest="action",required=True)
    issue=commands.add_parser("issue")
    issue.add_argument("--request",required=True,help="Existing request ID")
    issue.add_argument("--reviewer",required=True)
    issue.add_argument("--role",choices=desk.ROLES,required=True)
    issue.add_argument("--expires-at",required=True,help="ISO 8601 timestamp, including UTC offset")
    issue.add_argument("--out",required=True,type=Path,help="New private credential file, never stdout")
    revoke=commands.add_parser("revoke")
    revoke.add_argument("--credential-id",required=True)
    a=parser.parse_args()
    try:
        if a.action=="issue":
            result=desk.issue_credential(a.db,a.request,a.reviewer,a.role,a.expires_at,a.out)
        else:
            result=desk.revoke_credential(a.db,a.credential_id)
    except desk.DeskError as exc:
        print(json.dumps({"error":str(exc),"status":exc.status},ensure_ascii=False),file=sys.stderr)
        return 2
    except (OSError,sqlite3.Error) as exc:
        print(json.dumps({"error":str(exc)},ensure_ascii=False),file=sys.stderr)
        return 2
    print(json.dumps(result,ensure_ascii=False))
    return 0


if __name__=="__main__":
    sys.exit(main())
