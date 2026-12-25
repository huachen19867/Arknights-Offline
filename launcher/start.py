"""Windows x64 launcher. No administrator privileges or global network changes."""
import ctypes
import json
import msvcrt
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.request
import winreg

sys.path.insert(0, str(Path(__file__).resolve().parent))
from prepare import HOME, JAR, JDK, LIBS, LOG, MYSQL, QUIET, ROOT, RUN, prepare

DB, JAVA, SECONDARY, API, GM = 13316, 18029, 18650, 18030, 18899
HOST = "127.0.0.1"
VERSION = {"resVersion": "26-12-04-09-50-50-85827892", "clientVersion": "2.8.01"}
DATA = HOME / "mysql-data"
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))
APP = HOME / "app"


def find_client():
    roots = [ROOT, ROOT.parent]
    if os.getenv("ARK_CLIENT_DIR"):
        return locate([Path(os.environ["ARK_CLIENT_DIR"])])
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for key in (r"Software\Microsoft\Windows\CurrentVersion\Uninstall",
                    r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"):
            try:
                with winreg.OpenKey(hive, key) as entries:
                    for i in range(winreg.QueryInfoKey(entries)[0]):
                        try:
                            with winreg.OpenKey(entries, winreg.EnumKey(entries, i)) as item:
                                title = winreg.QueryValueEx(item, "DisplayName")[0].lower()
                                if any(s in title for s in ("鹰角", "hypergryph", "明日方舟", "arknights")):
                                    roots.append(Path(winreg.QueryValueEx(item, "InstallLocation")[0]))
                        except OSError:
                            continue
            except OSError:
                continue
    return locate(roots)


def locate(roots):
    for root in roots:
        if not root.is_absolute() or str(root).startswith("\\\\"):
            continue
        for folder in (root, root / "games/Arknights", root / "Arknights"):
            if (folder / "Arknights.exe").is_file() and (folder / "Arknights_Data").is_dir():
                return folder


def guard_children():
    # Windows x64 JOBOBJECT_EXTENDED_LIMIT_INFORMATION, kill only this process tree on exit.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = ctypes.c_void_p
    job = ctypes.c_void_p(kernel.CreateJobObjectW(None, None))
    limits = ctypes.create_string_buffer(144)
    ctypes.c_uint32.from_buffer(limits, 16).value = 0x2000
    if (not job or not kernel.SetInformationJobObject(job, 9, limits, len(limits))
            or not kernel.AssignProcessToJobObject(job, ctypes.c_void_p(-1))):
        raise ctypes.WinError(ctypes.get_last_error())
    # Keep the non-inheritable handle open until the launcher itself exits.


def check_ports():
    for port in (DB, JAVA, SECONDARY, API, GM):
        with socket.socket() as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                s.bind((HOST, port))
            except OSError as exc:
                raise RuntimeError(f"端口 {port} 不可用，未接管占用端口的服务") from exc


def wait_for(proc, ports, name):
    for _ in range(180):
        if proc.poll() is not None:
            raise RuntimeError(f"{name} 提前退出，请检查 logs/{name}.log")
        output = subprocess.check_output(
            [str(Path(os.environ["SystemRoot"]) / "System32/netstat.exe"), "-ano", "-p", "tcp"],
            creationflags=QUIET).decode("ascii", "ignore")
        listening = {line.split()[1] for line in output.splitlines()
                     if "LISTENING" in line and line.split()[-1] == str(proc.pid)}
        expected = {f"{HOST}:{port}" for port in ports}
        if listening - expected:
            raise RuntimeError(f"{name} 监听了预期范围外的端口")
        if expected == listening:
            return
        time.sleep(.5)
    raise TimeoutError(f"{name} 启动超时，请检查日志")


def request(port, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(f"http://{HOST}:{port}{path}", data,
                                 {"Content-Type": "application/json"})
    with LOCAL.open(req, timeout=45) as response:
        return json.load(response)


def save(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def configure(config):
    keyfile = HOME / "local.json"
    if not keyfile.exists():
        if DATA.exists():
            raise RuntimeError("旧存档缺少 local.json，已停止以保护数据。请恢复同一份备份。")
        save(keyfile, {k: secrets.token_hex(24) for k in ("db", "admin", "gm", "profile")})
    keys = json.loads(keyfile.read_bytes())
    config["server"].update(http=JAVA, https=SECONDARY, enableServer=True, captcha=False,
                            url=f"http://{HOST}:{JAVA}", GMKey=keys["gm"])
    config["database"].update(host=HOST, port=DB, dbname="arknights", user="offline",
                              password=keys["db"])
    config["version"]["Windows"] = VERSION
    config["clientFuncVer"] = "80.0.0"
    cfg = config["network"]["configs"]["V078"]
    for k, v in cfg["network"].items():
        if isinstance(v, str) and v.startswith("http://127.0.0.1:10029"):
            cfg["network"][k] = v.replace(":10029", f":{JAVA}")
    cfg["network"]["gs"] = f"http://{HOST}:{API}"
    config["network"].update(funcVer="V080", configs={"V080": cfg})
    config["file_path"] = ""
    config["assets"].update(enableRedirect=False, localFiles=[])
    save(RUN / "config.json", config)
    return keys


def init_db(keys):
    mysql = [MYSQL / "bin/mysqld.exe", "--no-defaults", "--console", f"--basedir={MYSQL}"]
    if not DATA.exists():
        print("初始化本机专用数据库 …")
        with tempfile.TemporaryDirectory(dir=HOME) as tmp, (LOG / "init.log").open("ab") as log:
            stage = Path(tmp) / "data"
            subprocess.run([*mysql, "--initialize-insecure", "--skip-networking", f"--datadir={stage}"],
                           stdout=log, stderr=subprocess.STDOUT, creationflags=QUIET, check=True)
            stage.rename(DATA)
    if not (DATA / "auto.cnf").is_file():
        raise RuntimeError("数据库目录不完整，已停止，未重建存档")
    sql = HOME / "first-start.sql"
    if not (DATA / "offline.ready").exists():
        if not all(len(v) == 48 and all(c in "0123456789abcdef" for c in v)
                   for v in (keys["db"], keys["admin"])):
            raise ValueError("本机凭据格式错误")
        sql.write_text(
            f"ALTER USER 'root'@'localhost' IDENTIFIED BY '{keys['admin']}';\n"
            "CREATE DATABASE IF NOT EXISTS arknights CHARACTER SET utf8mb4;\n"
            f"CREATE USER IF NOT EXISTS 'offline'@'127.0.0.1' IDENTIFIED BY '{keys['db']}';\n"
            "GRANT ALL PRIVILEGES ON arknights.* TO 'offline'@'127.0.0.1';\n",
            encoding="ascii")
        mysql.append(f"--init-file={sql}")
    return [*mysql, f"--datadir={DATA}", "--no-monitor", "--mysqlx=OFF", "--bind-address=127.0.0.1",
            f"--port={DB}", "--skip-log-bin", "--local-infile=OFF"]


def connect(keys, admin=False):
    import pymysql
    return pymysql.connect(host=HOST, port=DB, user="root" if admin else "offline",
                           password=keys["admin" if admin else "db"], database="arknights",
                           connect_timeout=3, read_timeout=5, autocommit=True)


def wait_java(proc, offset):
    # Tomcat opens its sockets before Java has loaded the data and created tables.
    with (LOG / "java.log").open("rb") as log:
        log.seek(offset)
        text = b""
        for _ in range(240):
            text = text[-256:] + log.read()
            if "启动完成!".encode() in text and b"[main]" in text:
                return
            if proc.poll() is not None:
                break
            time.sleep(.5)
    raise RuntimeError("Java 服务未能完成数据加载，请检查 logs/java.log")


def profile(keys):
    with connect(keys) as conn, conn.cursor() as cur:
        cur.execute("SHOW TABLES")
        if not {"account", "mail", "orders"} <= {row[0] for row in cur.fetchall()}:
            raise RuntimeError("Java 服务尚未建好账号表，请检查 logs/java.log")
        cur.execute("SELECT uid,secret,JSON_LENGTH(user) FROM account ORDER BY uid LIMIT 1")
        row = cur.fetchone()
        if not row:
            result = request(JAVA, "/user/register", {"account": "offline", "password": keys["profile"]})
            if result.get("result") != 0:
                raise RuntimeError("独立账号初始化失败")
            cur.execute("SELECT uid,secret,JSON_LENGTH(user) FROM account WHERE phone='offline'")
            row = cur.fetchone()
        uid, token, size = row
        if not size:
            result = request(API, "/account/login", {"clientVersion": VERSION["clientVersion"],
                                                     "assetsVersion": VERSION["resVersion"], "token": token})
            if int(result.get("data", {}).get("uid", -1)) != uid:
                raise RuntimeError("本地账号未能加载初始存档")
            synced = request(API, "/account/syncData", {})
            if synced.get("result") != 0 or not synced.get("user", {}).get("rlv2"):
                raise RuntimeError("本机数据同步失败，请查看 logs/shim.log")
        cur.execute("SELECT JSON_LENGTH(user) FROM account WHERE uid=%s", (uid,))
        if not cur.fetchone()[0]:
            raise RuntimeError("初始化后存档仍为空")
        return uid


def services(config, check, client=None):
    check_ports()
    keys = configure(config)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("ARK_")}
    env.update(ARK_HOME=str(HOME), ARK_DB_USER="offline", ARK_DB_PASSWORD=keys["db"], ARK_DB_PORT=str(DB),
               ARK_DB_DATABASE="arknights", ARK_EXCEL_DIR=str(RUN / "data/excel"), NO_PROXY="*")
    for name in ("JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS", "JDK_JAVA_OPTIONS", "SPRING_APPLICATION_JSON"):
        env.pop(name, None)
    running = []

    def start(name, args, ports, cwd):
        print("启动", name)
        with (LOG / (name + ".log")).open("ab") as log:
            proc = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=log,
                                    stderr=subprocess.STDOUT, creationflags=QUIET)
        running.append(proc)
        wait_for(proc, ports, name)
        return proc

    def python_service(name, *args):
        return [sys.executable, "-B", "-X", "utf8", "-u", str(Path(__file__).resolve()), "--child", name, *args]

    db = None
    try:
        db = start("mysql", init_db(keys), [DB], HOME)
        with connect(keys) as conn:
            conn.ping(reconnect=False)
        (DATA / "offline.ready").touch()
        (HOME / "first-start.sql").unlink(missing_ok=True)
        log = LOG / "java.log"
        offset = log.stat().st_size if log.exists() else 0
        java = start("java", [JDK / "bin/java.exe", "-Dfile.encoding=UTF-8", "-jar", JAR,
                              "--server.address=127.0.0.1"], [JAVA, SECONDARY], RUN)
        wait_java(java, offset)
        shutil.copytree(ROOT / "gm", APP / "gm", dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("*.pyc", "__pycache__", "backups", "state.json",
                                                      "rules.json", "runtime", "*.log"))
        if client:
            env["ARK_CLIENT_DIR"] = str(client)
        start("shim", python_service("shim", "--listen", str(API), "--upstream", f"http://{HOST}:{JAVA}"),
              [API], APP)
        env.pop("ARK_CLIENT_DIR", None)
        uid = profile(keys)
        start("gm", python_service("server", "--port", str(GM), "--no-scheduler"), [GM], APP)
        accounts = request(GM, "/api/accounts")["accounts"]
        if uid not in {a["uid"] for a in accounts} or any("secret" in a for a in accounts):
            raise RuntimeError("GM 未读取到本机账号")
        print(f"本地后台已就绪，独立存档 UID {uid}。管理页 http://{HOST}:{GM}/")
        print("此版本不连接官服客户端。请勿输入真实手机号、验证码或密码。")
        if not check:
            os.startfile(f"http://{HOST}:{GM}/")
            print("在本窗口按 Enter 正常关闭本次后台。")
            while True:
                if any(p.poll() is not None for p in running):
                    raise RuntimeError("有服务提前停止，请查看日志")
                if msvcrt.kbhit() and msvcrt.getwch() == "\r":
                    break
                time.sleep(.2)
    finally:
        for p in reversed(running):
            if p.poll() is not None:
                continue
            if p is db:
                try:
                    with connect(keys, admin=True) as conn, conn.cursor() as cur:
                        cur.execute("SHUTDOWN")
                    p.wait(timeout=30)
                    continue
                except Exception:
                    print("数据库未确认正常关闭，请检查 logs/mysql.log")
            p.terminate()
            p.wait(timeout=15)


def main():
    if sys.argv[1:2] == ["--child"]:
        import runpy
        sys.path[:0] = [str(APP), *(str(HOME / n) for n in LIBS)]
        module = {"server": "gm.server", "shim": "gm.shim"}[sys.argv[2]]
        del sys.argv[1:3]
        runpy.run_module(module, run_name="__main__")
        return
    sys.path.insert(0, str(ROOT))
    from gm.clientassets import inspect_install
    client = find_client()
    usable, message = inspect_install(client)
    print(message, "（只读检查，不启动游戏或切换登录）")
    if "--client-only" in sys.argv:
        sys.exit(0 if usable else 2)
    guard_children()
    HOME.mkdir(parents=True, exist_ok=True)
    with (HOME / "launcher.lock").open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("已有一个启动器正在运行") from exc
        check_ports()
        services(prepare(), "--check" in sys.argv, client if usable else None)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as error:
        LOG.mkdir(parents=True, exist_ok=True)
        with (LOG / "launcher.log").open("a", encoding="utf-8") as log:
            traceback.print_exc(file=log)
        print("启动失败", str(error))
        sys.exit(1)
