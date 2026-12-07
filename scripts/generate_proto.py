import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROTO_DIR = ROOT / "proto"
TARGETS = [
    ROOT / "services" / "portfolio" / "app" / "proto",
    ROOT / "services" / "orders" / "app" / "proto",
]
IMAGE_TAG = "papertrade-proto-gen:local"


def fix_relative_import(grpc_file: Path) -> None:
    text = grpc_file.read_text(encoding="utf-8")
    if "from . import ledger_pb2 as ledger__pb2" in text:
        return
    updated, count = re.subn(
        r"^import ledger_pb2 as ledger__pb2$",
        "from . import ledger_pb2 as ledger__pb2",
        text,
        flags=re.MULTILINE,
    )
    if count == 0:
        raise RuntimeError(f"import ledger_pb2 non trovato in {grpc_file}")
    grpc_file.write_text(updated, encoding="utf-8")


def run_protoc_in_docker() -> None:
    subprocess.run(
        ["docker", "build", "-f", str(PROTO_DIR / "Dockerfile.gen"), "-t", IMAGE_TAG, str(PROTO_DIR)],
        check=True,
    )
    for target in TARGETS:
        target.mkdir(parents=True, exist_ok=True)
        (target / "__init__.py").write_text("", encoding="utf-8")
        rel_target = target.relative_to(ROOT).as_posix()
        cmd = [
            "docker",
            "run",
            "--rm",
            "-v",
            f"{ROOT}:/work",
            IMAGE_TAG,
            "python",
            "-m",
            "grpc_tools.protoc",
            "-Iproto",
            f"--python_out={rel_target}",
            f"--pyi_out={rel_target}",
            f"--grpc_python_out={rel_target}",
            "proto/ledger.proto",
        ]
        subprocess.run(cmd, check=True)
        fix_relative_import(target / "ledger_pb2_grpc.py")


if __name__ == "__main__":
    run_protoc_in_docker()
    print("Stub gRPC generati in portfolio e orders.")
