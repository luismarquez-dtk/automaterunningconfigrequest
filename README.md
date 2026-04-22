# GigaVUE-OS Diagnostic Collector

Script Python que automatiza la recolección de `show diag-detail` en equipos
GigaVUE-OS via SSH y transfiere los resultados por SCP o FTP.

---

## Requisitos

- Python 3.10+
- CentOS con acceso de red a los equipos GigaVUE-OS

### Instalación de dependencias

```bash
pip install paramiko scp
```

---

## Archivos

```
gigavue_collector.py   ← script principal
inventory.json         ← lista de equipos (editar con tus datos)
output/                ← directorio con los .txt generados (se crea automáticamente)
gigavue_collector.log  ← log de ejecución
```

---

## Uso

### Opción 1 – Un solo equipo

```bash
python3 gigavue_collector.py \
  --host 192.168.1.10 \
  --username admin \
  --password secreto123 \
  --enable-password enable456
```

### Opción 2 – Múltiples equipos (inventario JSON)

```bash
python3 gigavue_collector.py \
  --inventory inventory.json
```

### Opción 3 – Con transferencia SCP al terminar

```bash
python3 gigavue_collector.py \
  --inventory inventory.json \
  --scp \
  --remote-host 10.0.0.50 \
  --remote-user backup_user \
  --remote-password backup_pass \
  --remote-path /backups/gigavue/
```

### Opción 4 – Con transferencia FTP al terminar

```bash
python3 gigavue_collector.py \
  --inventory inventory.json \
  --ftp \
  --remote-host 10.0.0.60 \
  --remote-user ftpuser \
  --remote-password ftppass \
  --remote-path /diag/
```

---

## Formato del inventario JSON

```json
[
  {
    "host": "192.168.1.10",
    "username": "admin",
    "password": "secreto123",
    "enable_password": "enable456"    <- opcional, usa la misma si no se define
  }
]
```

---

## Salida

Los archivos se guardan en `output/` con el formato:

```
<hostname>_<YYYYMMDD_HHMMSS>_diag.txt
```

Ejemplo: `192.168.1.10_20260422_143022_diag.txt`

---

## Deshabilitar paginación (recomendado)

En equipos GigaVUE-OS con salidas largas, deshabilitá la paginación antes de
ejecutar el diagnóstico. Podés descomentar esta línea en el script:

```python
# _send(channel, "no cli session paging enable")
```

---

## Notas de seguridad

- No guardes contraseñas en texto plano en producción.
- Considerá usar variables de entorno o un gestor de secretos (HashiCorp Vault, etc.).
- El script acepta hosts por IP o FQDN.
