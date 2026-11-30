import os
import shutil
import subprocess
import zipfile

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.environ.get("TOOLS_DIR", r"D:\pocof5\zhongbao_assistant\build_tools")
STUBS_DIR = os.environ.get("STUBS_DIR", r"D:\pocof5\zhongbao_assistant\MeituanMonitor\xposed_stubs")

FRAMEWORK_JAR = os.path.join(TOOLS_DIR, "android.jar")
R8_JAR = os.path.join(TOOLS_DIR, "r8.jar")
AAPT2_EXE = os.path.join(TOOLS_DIR, "aapt2.exe")
UBER_SIGNER = os.path.join(TOOLS_DIR, "uber-apk-signer.jar")
JDK_BIN = os.environ.get("JDK_BIN", r"C:\Program Files\Eclipse Adoptium\jdk-17.0.18.8-hotspot\bin")
JAVA_EXE = os.path.join(JDK_BIN, "java.exe")
JAVAC_EXE = os.path.join(JDK_BIN, "javac.exe")

RES_DIR = os.path.join(ROOT_DIR, "src", "main", "res")
MANIFEST_XML = os.path.join(ROOT_DIR, "src", "main", "AndroidManifest.xml")
JAVA_SRC_DIR = os.path.join(ROOT_DIR, "src", "main", "java")
ASSETS_DIR = os.path.join(ROOT_DIR, "src", "main", "assets")

BUILD_DIR = os.path.join(ROOT_DIR, "build")
if os.path.exists(BUILD_DIR):
    shutil.rmtree(BUILD_DIR)
os.makedirs(BUILD_DIR, exist_ok=True)

COMPILED_RES = os.path.join(BUILD_DIR, "compiled_res.zip")
BASE_APK = os.path.join(BUILD_DIR, "base_unaligned.apk")
CLASSES_DIR = os.path.join(BUILD_DIR, "classes")
DEX_DIR = os.path.join(BUILD_DIR, "dex")
DIST_DIR = os.path.join(BUILD_DIR, "dist")
OUTPUT_APK = os.path.join(ROOT_DIR, "HideUsbDev.apk")

os.makedirs(CLASSES_DIR, exist_ok=True)
os.makedirs(DEX_DIR, exist_ok=True)
os.makedirs(DIST_DIR, exist_ok=True)


def run_step(cmd, label):
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        print(f"[{label}] FAILED:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")
        raise SystemExit(1)
    return res


print("[1/6] Running aapt2 compile...")
run_step([AAPT2_EXE, "compile", "--dir", RES_DIR, "-o", COMPILED_RES], "aapt2 compile")

print("[2/6] Running aapt2 link...")
run_step([
    AAPT2_EXE, "link",
    "-I", FRAMEWORK_JAR,
    "--manifest", MANIFEST_XML,
    "-o", BASE_APK,
    "--java", JAVA_SRC_DIR,
    COMPILED_RES,
    "--auto-add-overlay",
], "aapt2 link")

print("[3/6] Compiling Java code with javac...")
java_files = []
for base in (JAVA_SRC_DIR, STUBS_DIR):
    for r, _, files in os.walk(base):
        for f in files:
            if f.endswith(".java"):
                java_files.append(os.path.join(r, f))

run_step([
    JAVAC_EXE,
    "-encoding", "UTF-8",
    "--release", "11",
    "-cp", FRAMEWORK_JAR,
    "-d", CLASSES_DIR,
    *java_files,
], "javac")

print("[4/6] Running d8 to create classes.dex...")
stubs_class_dir = os.path.join(CLASSES_DIR, "de")
if os.path.exists(stubs_class_dir):
    shutil.rmtree(stubs_class_dir)

class_files = []
for r, _, files in os.walk(CLASSES_DIR):
    for f in files:
        if f.endswith(".class"):
            class_files.append(os.path.join(r, f).replace("\\", "/"))

argfile = os.path.join(BUILD_DIR, "d8_inputs.txt")
with open(argfile, "w", encoding="utf-8") as af:
    af.write("\n".join(class_files))

run_step([
    JAVA_EXE, "-cp", R8_JAR,
    "com.android.tools.r8.D8",
    "--min-api", "29",
    "--lib", FRAMEWORK_JAR,
    "--output", DEX_DIR,
    f"@{argfile}",
], "d8")

print("[5/6] Packaging classes.dex and assets into APK...")
with zipfile.ZipFile(BASE_APK, "a") as z:
    z.write(os.path.join(DEX_DIR, "classes.dex"), "classes.dex")
    z.write(os.path.join(ASSETS_DIR, "xposed_init"), "assets/xposed_init")

print("[6/6] Signing APK with uber-apk-signer...")
run_step([JAVA_EXE, "-jar", UBER_SIGNER, "--apks", BASE_APK, "--out", DIST_DIR], "uber-apk-signer")

signed_apk = None
for f in os.listdir(DIST_DIR):
    if f.endswith(".apk") and "aligned" in f:
        signed_apk = os.path.join(DIST_DIR, f)
        break

if not signed_apk:
    raise SystemExit("Signed APK not found!")

shutil.copy2(signed_apk, OUTPUT_APK)
print(f"Build OK -> {OUTPUT_APK} ({os.path.getsize(OUTPUT_APK)} bytes)")
