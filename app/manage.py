import argparse
import getpass

from sqlalchemy import select

from .db import Base, User, connect
from .security import password_hash
from .settings import Settings


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init-db")
    create = sub.add_parser("create-user")
    create.add_argument("username")
    args = p.parse_args()
    cfg = Settings.from_env()
    engine, DB = connect(cfg.database_url)
    if args.cmd == "init-db":
        Base.metadata.create_all(engine)
        print("Schema ready")
        return
    from .main import USERNAME

    if not USERNAME.fullmatch(args.username):
        p.error("Invalid username")
    a = getpass.getpass("Test password: ")
    b = getpass.getpass("Repeat: ")
    if a != b or not 12 <= len(a) <= 256:
        p.error("Passwords must match and be 12–256 characters")
    with DB.begin() as db:
        if db.scalar(select(User).where(User.username == args.username)):
            p.error("User already exists")
        db.add(
            User(
                username=args.username, password_hash=password_hash.hash(a), active=True
            )
        )
    print("Test user created")


if __name__ == "__main__":
    main()
