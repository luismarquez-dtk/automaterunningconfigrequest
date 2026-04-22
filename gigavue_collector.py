#!/usr/bin/env python3
"""
GigaVUE-OS Diagnostic Collector
Automatiza la recolección de 'show diag-detail' en equipos GigaVUE-OS
via SSH y transfiere los resultados por SCP o FTP.

Dependencias:
    pip install paramiko scp
"""

import argparse
import ftplib
import json
import logging
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import paramiko
from scp import SCPClient

# ─────────────────────────────────────────────
#  LOGGING
# ─────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("gigavue_collector.log"),
    ],
)
log = logging.getLogger(__name__)


# ─────────────────────────────────────────────
#  CONSTANTES GigaVUE-OS
# ─────────────────────────────────────────────
SSH_PORT        = 22
SSH_TIMEOUT     = 30          # segundos para conectar
CMD_TIMEOUT     = 60          # segundos para esperar respuesta
RECV_BUFFER     = 65535
ENABLE_PROMPT   = re.compile(r"#\s*$")            # prompt en modo enable
LOGIN_PROMPT    = re.compile(r">\s*$")             # prompt en modo user
PASSWORD_PROMPT = re.compile(r"[Pp]assword.*:\s*$")
ENABLE_CMD      = "enable"
SESSION_CMD     = "no cli session paging enable"
DIAG_CMD        = "show diag-detail"
PAUSE_AFTER_CMD = 2           # segundos tras enviar comando


# ─────────────────────────────────────────────
#  HELPERS SSH
# ─────────────────────────────────────────────
def _wait_for_prompt(channel, patterns: list[re.Pattern], timeout: int = CMD_TIMEOUT) -> str:
    """Lee del canal SSH hasta detectar uno de los patrones."""
    output = "falló el comando wn "
    deadline = time.time() + timeout
    while time.time() < deadline:
        if channel.recv_ready():
            chunk = channel.recv(RECV_BUFFER).decode("utf-8", errors="replace")
            output += chunk
            for pat in patterns:
                if pat.search(output):
                    return output
        time.sleep(0.2)
    raise TimeoutError(f"Tiempo de espera agotado esperando prompt. Salida recibida:\n{output}")


def _send(channel, command: str) -> None:
    channel.send(command + "\n")
    time.sleep(PAUSE_AFTER_CMD)


def collect_diag(host: str, username: str, password: str,
                 enable_password: str | None = None) -> str:
    """
    Abre una sesión SSH interactiva al equipo GigaVUE-OS,
    entra a modo enable y ejecuta 'show diag-detail'.
    Retorna la salida completa como string.
    """
    log.info(f"[{host}] Conectando por SSH…")
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    try:
        client.connect(
            hostname=host,
            port=SSH_PORT,
            username=username,
            password=password,
            timeout=SSH_TIMEOUT,
            look_for_keys=False,
            allow_agent=False,
        )
    except paramiko.AuthenticationException:
        raise RuntimeError(f"[{host}] Fallo de autenticación. Verificá usuario/contraseña.")
    except Exception as e:
        raise RuntimeError(f"[{host}] No se pudo conectar: {e}")

    channel = client.invoke_shell()
    log.info(f"[{host}] Sesión SSH establecida. Esperando prompt inicial…")

    # ── Esperar prompt inicial (user mode ">")
    try:
        _wait_for_prompt(channel, [LOGIN_PROMPT, ENABLE_PROMPT])
    except TimeoutError as e:
        log.warning(f"[{host}] {e} – intentando continuar de todas formas.")

    # ── Entrar a modo enable
    log.info(f"[{host}] Ejecutando: {ENABLE_CMD}")
    _send(channel, ENABLE_CMD)

    # GigaVUE puede pedir contraseña de enable
    buf = _wait_for_prompt(channel, [ENABLE_PROMPT, PASSWORD_PROMPT])
    if PASSWORD_PROMPT.search(buf):
        ep = enable_password or password
        log.info(f"[{host}] Enviando contraseña de enable…")
        _send(channel, ep)
        _wait_for_prompt(channel, [ENABLE_PROMPT])

    log.info(f"[{host}] Modo enable alcanzado. Ejecutando: {SESSION_CMD}")

        # ── Ejecutar no cli session paging enable
    _send(channel, SESSION_CMD)
    # GigaVUE puede paginar; desactivar paginación antes si querés:
    # _send(channel, "no cli session paging enable")
    output = _wait_for_prompt(channel, [ENABLE_PROMPT], timeout=120)

    log.info(f"[{host}] Paginación desactivada. Ejecutando: {DIAG_CMD}")

    # ── Ejecutar show diag-detail
    _send(channel, DIAG_CMD)
    # GigaVUE puede paginar; desactivar paginación antes si querés:
    # _send(channel, "no cli session paging enable")
    output = _wait_for_prompt(channel, [ENABLE_PROMPT], timeout=120)

    channel.close()
    client.close()
    log.info(f"[{host}] Recolección completada.")
    return output


# ─────────────────────────────────────────────
#  GUARDAR LOCALMENTE
# ─────────────────────────────────────────────
def save_output(host: str, content: str, output_dir: str = "output") -> Path:
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    # Sanitizar el hostname para usarlo en nombre de archivo
    safe_host = re.sub(r"[^\w\.\-]", "_", host)
    filename = Path(output_dir) / f"{safe_host}_{ts}_diag.txt"
    filename.write_text(content, encoding="utf-8")
    log.info(f"[{host}] Guardado localmente en: {filename}")
    return filename


# ─────────────────────────────────────────────
#  TRANSFERENCIA SCP
# ─────────────────────────────────────────────
def transfer_scp(local_file: Path, remote_host: str, remote_user: str,
                 remote_password: str, remote_path: str = "/tmp/") -> None:
    log.info(f"Transfiriendo {local_file} → {remote_host}:{remote_path} por SCP…")
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(
        hostname=remote_host,
        username=remote_user,
        password=remote_password,
        look_for_keys=False,
        allow_agent=False,
    )
    with SCPClient(client.get_transport()) as scp:
        scp.put(str(local_file), remote_path=remote_path)
    client.close()
    log.info(f"SCP completado → {remote_host}:{remote_path}{local_file.name}")


# ─────────────────────────────────────────────
#  TRANSFERENCIA FTP
# ─────────────────────────────────────────────
def transfer_ftp(local_file: Path, ftp_host: str, ftp_user: str,
                 ftp_password: str, remote_dir: str = "/") -> None:
    log.info(f"Transfiriendo {local_file} → ftp://{ftp_host}{remote_dir} …")
    with ftplib.FTP(ftp_host, ftp_user, ftp_password) as ftp:
        ftp.cwd(remote_dir)
        with open(local_file, "rb") as f:
            ftp.storbinary(f"STOR {local_file.name}", f)
    log.info(f"FTP completado → {ftp_host}{remote_dir}{local_file.name}")


# ─────────────────────────────────────────────
#  LEER INVENTARIO DE EQUIPOS (JSON)
# ─────────────────────────────────────────────
def load_inventory(path: str) -> list[dict]:
    """
    El archivo JSON tiene este formato:
    [
      {
        "host": "192.168.1.10",
        "username": "admin",
        "password": "secret",
        "enable_password": "enablesecret"   <- opcional
      },
      ...
    ]
    """
    with open(path) as f:
        devices = json.load(f)
    log.info(f"Inventario cargado: {len(devices)} equipo(s).")
    return devices


# ─────────────────────────────────────────────
#  MAIN
# ─────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser(
        description="GigaVUE-OS Diagnostic Collector – recolecta 'show diag-detail' via SSH"
    )

    # ── Fuente de equipos
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--inventory", help="Archivo JSON con lista de equipos")
    src.add_argument("--host",     help="Host único (requiere --username y --password)")

    # ── Credenciales para host único
    parser.add_argument("--username",        help="Usuario SSH")
    parser.add_argument("--password",        help="Contraseña SSH")
    parser.add_argument("--enable-password", help="Contraseña enable (si difiere del SSH)")

    # ── Salida local
    parser.add_argument("--output-dir", default="output",
                        help="Directorio local para guardar los .txt (default: output/)")

    # ── Transferencia
    trans = parser.add_mutually_exclusive_group()
    trans.add_argument("--scp",  action="store_true", help="Transferir resultados por SCP")
    trans.add_argument("--ftp",  action="store_true", help="Transferir resultados por FTP")

    # ── Destino remoto
    parser.add_argument("--remote-host",     help="Host destino SCP/FTP")
    parser.add_argument("--remote-user",     help="Usuario destino SCP/FTP")
    parser.add_argument("--remote-password", help="Contraseña destino SCP/FTP")
    parser.add_argument("--remote-path",     default="/tmp/",
                        help="Ruta remota (default: /tmp/)")

    args = parser.parse_args()

    # ── Construir lista de dispositivos
    if args.inventory:
        devices = load_inventory(args.inventory)
    else:
        if not args.username or not args.password:
            parser.error("--host requiere --username y --password")
        devices = [{
            "host": args.host,
            "username": args.username,
            "password": args.password,
            "enable_password": args.enable_password,
        }]

    # ── Validar parámetros de transferencia
    if (args.scp or args.ftp) and not (args.remote_host and args.remote_user and args.remote_password):
        parser.error("--scp/--ftp requieren --remote-host, --remote-user y --remote-password")

    # ── Procesar cada equipo
    results = {"ok": [], "fail": []}
    for dev in devices:
        host = dev["host"]
        try:
            output = collect_diag(
                host=host,
                username=dev["username"],
                password=dev["password"],
                enable_password=dev.get("enable_password"),
            )
            local_file = save_output(host, output, args.output_dir)

            # Transferencia opcional
            if args.scp:
                transfer_scp(local_file, args.remote_host, args.remote_user,
                             args.remote_password, args.remote_path)
            elif args.ftp:
                transfer_ftp(local_file, args.remote_host, args.remote_user,
                             args.remote_password, args.remote_path)

            results["ok"].append(host)

        except Exception as e:
            log.error(f"[{host}] ERROR: {e}")
            results["fail"].append({"host": host, "error": str(e)})

    # ── Resumen final
    log.info("=" * 55)
    log.info(f"RESUMEN: {len(results['ok'])} exitosos / {len(results['fail'])} fallidos")
    for f in results["fail"]:
        log.error(f"  FALLO → {f['host']}: {f['error']}")
    log.info("=" * 55)

    sys.exit(0 if not results["fail"] else 1)


if __name__ == "__main__":
    main()
