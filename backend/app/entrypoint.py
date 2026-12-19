"""Container entrypoint: runs the backend as an unprivileged user (uid/gid 10001).

/data is handed over to that user first (files from older versions belong to root). When the Docker socket is
mounted (legacy self-update without the host service) the process stays root, because the socket needs it.
"""
import os
import sys

UID = GID = int(os.environ.get("APP_UID", "10001"))


def chown_tree(root: str) -> None:
    for top, dirs, files in os.walk(root):
        for name in [top, *(os.path.join(top, n) for n in dirs + files)]:
            try:
                st = os.lstat(name)
                if st.st_uid != UID or st.st_gid != GID:
                    os.lchown(name, UID, GID)
            except OSError as e:
                print(f"entrypoint: {name}: {e}", file=sys.stderr, flush=True)


def main() -> None:
    args = sys.argv[1:]
    if not args:
        sys.exit("entrypoint: no command")
    if os.getuid() == 0 and os.environ.get("RUN_AS_ROOT", "") not in ("1", "true"):
        if os.path.exists(os.environ.get("DOCKER_SOCKET", "/var/run/docker.sock")):
            print("entrypoint: Docker socket je připojený – backend běží jako root. Doporučeno: služba na hostiteli "
                  "(deploy/hc-host.sh) a socket z docker-compose.yml odebrat.", flush=True)
        else:
            data = os.environ.get("DATA_DIR", "/data")
            os.makedirs(data, exist_ok=True)
            chown_tree(data)
            os.setgroups([])
            os.setgid(GID)
            os.setuid(UID)
            os.environ["HOME"] = data
    os.execvp(args[0], args)


if __name__ == "__main__":
    main()
