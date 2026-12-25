"""Install pinned dependencies and build a separate loopback-only service."""
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
HOME = Path(os.environ["ARK_HOME"]).resolve()
CACHE = HOME / "cache"
LOG = HOME / "logs"
RUN = HOME / "service"
SOURCE = HOME / "baseline"
UPSTREAM = "https://github.com/loongling/LocalArknights.git"
BASE = "c53787baddd65ab6b465c9f6074f705b7790b324"
PACKAGES = json.loads((HERE / "packages.json").read_bytes())
LIBS = ("pymysql", "cffi", "cryptography", "pycparser")
GIT = HOME / "git/cmd/git.exe"
JDK = HOME / "jdk/jdk-17.0.20.1+1"
MYSQL = HOME / "mysql/mysql-8.0.40-winx64"
MVN = HOME / "maven/apache-maven-3.9.9/bin/mvn.cmd"
JAR = RUN / "offline.jar"
TABLES = HERE / "tables.json"
QUIET = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fetch(url, checksum, target):
    if target.is_file() and digest(target) == checksum:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=120) as resp, part.open("wb") as out:
                shutil.copyfileobj(resp, out, 1024 * 1024)
            if digest(part) != checksum:
                raise ValueError("下载校验失败，请核对网络与上游文件 " + target.name)
            part.replace(target)
            return target
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def install(name):
    url, checksum = PACKAGES[name]
    dest = HOME / name
    marker = dest / ".sha256"
    if marker.exists() and marker.read_text() == checksum:
        return
    print("准备依赖", name)
    archive = fetch(url, checksum, CACHE / (name + ".zip"))
    with tempfile.TemporaryDirectory(dir=HOME) as tmp:
        stage = Path(tmp) / "package"
        with zipfile.ZipFile(archive) as src:
            src.extractall(stage)
        (stage / ".sha256").write_text(checksum)
        if dest.exists():
            dest.rename(HOME / (name + ".old-" + str(time.time_ns())))
        stage.rename(dest)


def command(args, cwd, **env):
    with (LOG / "build.log").open("ab") as log:
        result = subprocess.run(args, cwd=cwd, env=dict(os.environ, **env),
                                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                creationflags=QUIET)
    if result.returncode:
        raise RuntimeError(f"{Path(args[0]).name} {args[1]} 失败，请检查 logs/build.log")


def baseline():
    # Sparse checkout excludes upstream archives, runtime logs and sample users.
    if not SOURCE.exists():
        print("下载固定版本的 Java 源码与初始表 …")
        with tempfile.TemporaryDirectory(dir=HOME) as tmp:
            stage = Path(tmp) / "tree"
            stage.mkdir()
            def git(*args):
                command([GIT, *args], stage, GIT_TERMINAL_PROMPT="0",
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
            git("init", "-q")
            git("config", "core.autocrlf", "false")
            git("remote", "add", "origin", UPSTREAM)
            git("config", "remote.origin.promisor", "true")
            git("config", "remote.origin.partialclonefilter", "blob:none")
            git("fetch", "--depth=1", "--filter=blob:none", "origin", BASE)
            git("sparse-checkout", "set", "--no-cone", "/src/", "/pom.xml",
                "/LocalArknights_rootlocation/data/", "/LocalArknights_rootlocation/config.json")
            git("checkout", "--detach", BASE)
            stage.rename(SOURCE)
    rev = subprocess.check_output([GIT, "rev-parse", "HEAD"], cwd=SOURCE,
                                  creationflags=QUIET).decode().strip()
    if rev != BASE:
        raise RuntimeError("上游版本不匹配，未修改已有数据")
    return SOURCE / "LocalArknights_rootlocation"


def build():
    integration = ROOT / "integration"
    patch = integration / "localarknights.patch"
    fingerprint = "".join(digest(p) for p in [Path(__file__), patch,
                          *sorted(integration.rglob("*.java"))])
    marker = RUN / "build.id"
    if JAR.exists() and marker.exists() and marker.read_text() == fingerprint + digest(JAR):
        return
    print("应用公开修复，首次从 Maven 构建后台 …")
    with tempfile.TemporaryDirectory(dir=HOME) as tmp:
        work = Path(tmp)
        shutil.copytree(SOURCE / "src", work / "src")
        shutil.copyfile(SOURCE / "pom.xml", work / "pom.xml")
        clean = work / "local.patch"
        clean.write_bytes(patch.read_bytes().replace(b"\r\n", b"\n"))
        # A parent repository can make git apply skip every path and still exit 0.
        command([GIT, "init", "-q"], work)
        command([GIT, "apply", "--whitespace=nowarn", clean], work)
        command([GIT, "apply", "--reverse", "--check", clean], work)
        targets = re.findall(r"^\+\+\+ b/(src/[^\n]+\.java)$", clean.read_text(encoding="utf-8"), re.M)
        if len(targets) != 10 or any(digest(work / p) == digest(SOURCE / p) for p in targets):
            raise RuntimeError("未能核实全部 Java 修复，已停止构建")
        shutil.copytree(integration / "src", work / "src", dirs_exist_ok=True)
        java = work / "src/main/java/com/hypergryph/arknights"

        def edit(name, old, new):
            path = java / name
            text = path.read_text(encoding="utf-8")
            if text.count(old) != 1:
                raise ValueError("无法确认源文件版本 " + name)
            path.write_text(text.replace(old, new), encoding="utf-8")
        edit("http.java", "connector.setPort(this.HttpPort);",
             'connector.setProperty("address", "127.0.0.1");\n        connector.setPort(this.HttpPort);')
        edit("game/account.java", 'LOGGER.info("Received JSON: " + JsonBody.toJSONString());', "")
        edit("game/account.java", 'LOGGER.warn("数据库找不到 \x60secret\x60: " + secret);',
             'LOGGER.warn("Unknown local session");')
        edit("ArknightsApplication.java", "(new console()).start();", "")
        edit("ArknightsApplication.java", "registry.addInterceptor(requestLoggerInterceptor);", "")
        edit("auth/u8.java", 'ArknightsApplication.LOGGER.info("Received JSON: " + JsonBody.toJSONString());', "")
        edit("auth/user.java", 'ArknightsApplication.LOGGER.info("JSON:" + JsonBody);', "")
        edit("asset/official.java", '@RequestMapping({"/{assetsHash}/{fileName}"})', "")
        # Execute Maven's Java entry directly, keeping all user paths out of cmd.exe.
        maven = MVN.parents[1]
        boot = next((maven / "boot").glob("plexus-classworlds-*.jar"))
        command([JDK / "bin/java.exe", "-Dfile.encoding=UTF-8", f"-Dmaven.home={maven}",
                 f"-Dclassworlds.conf={maven}/bin/m2.conf", f"-Dmaven.multiModuleProjectDirectory={work}",
                 f"-Dmaven.repo.local={HOME / 'm2'}",
                 "-classpath", boot, "org.codehaus.plexus.classworlds.launcher.Launcher",
                 "-s", maven / "conf/settings.xml", "-B", "-ntp", "-DskipTests", "package"],
                work, JAVA_HOME=str(JDK))
        (work / "target/hypergryph-1.9.3.jar").replace(JAR)
        marker.write_text(fingerprint + digest(JAR))


def tables(source):
    from tools.gold_notice import patch
    spec = json.loads(TABLES.read_bytes())
    dest = RUN / "data"
    marker = dest / "version.sha256"
    key = digest(TABLES) + digest(ROOT / "tools/gold_notice.py")
    if marker.exists() and marker.read_text() == key and all(
            (dest / "excel" / name).is_file() for name in spec["files"]):
        return
    print("准备 V080 数据表，首次运行需要下载 56 个文件 …")
    def download(name):
        return fetch(spec["base"] + "/" + name, spec["files"][name], CACHE / "excel" / name)
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for i, _ in enumerate(pool.map(download, spec["files"]), 1):
            if i % 10 == 0 or i == len(spec["files"]):
                print(f"校验完成 {i}/{len(spec['files'])}")
    with tempfile.TemporaryDirectory(dir=RUN) as tmp:
        stage = Path(tmp) / "data"
        shutil.copytree(source / "data", stage)
        for name in spec["files"]:
            path = stage / "excel" / name
            shutil.copyfile(CACHE / "excel" / name, path)
            if name in ("roguelike_topic_table.json", "roguelike_table.json"):
                path.write_bytes(patch(path.read_bytes(), name == "roguelike_table.json")[0])
        (stage / marker.name).write_text(key)
        if dest.exists():
            dest.rename(RUN / ("data.old-" + str(time.time_ns())))
        stage.rename(dest)


def prepare():
    for folder in (LOG, RUN, CACHE):
        folder.mkdir(parents=True, exist_ok=True)
    for name in PACKAGES:
        install(name)
    sys.path[:0] = [str(ROOT), *(str(HOME / n) for n in LIBS)]
    source = baseline()
    build()
    tables(source)
    return json.loads((source / "config.json").read_bytes())
