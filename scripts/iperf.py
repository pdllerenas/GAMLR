import argparse
import csv
import datetime as dt
import json
import signal
import subprocess
import threading
from pathlib import Path


class RotatingCsvWriter:
    """Size-based rotating CSV writer that preserves headers across rollovers."""

    def __init__(
        self,
        filepath: Path,
        fieldnames: list[str],
        max_bytes: int = 5 * 1024 * 1024,
        backup_count: int = 5,
    ) -> None:
        self.filepath = filepath
        self.fieldnames = fieldnames
        self.max_bytes = max_bytes
        self.backup_count = backup_count
        self.filepath.parent.mkdir(parents=True, exist_ok=True)
        self._file = None
        self._writer = None
        self._open()

    def _open(self) -> None:
        needs_header = not self.filepath.exists() or self.filepath.stat().st_size == 0
        self._file = self.filepath.open("a", newline="", encoding="utf-8")
        self._writer = csv.DictWriter(self._file, fieldnames=self.fieldnames)
        if needs_header:
            self._writer.writeheader()
            self._file.flush()

    def _rotate(self) -> None:
        self.close()
        if self.backup_count > 0:
            oldest = Path(f"{self.filepath}.{self.backup_count}")
            if oldest.exists():
                oldest.unlink()
            for idx in range(self.backup_count - 1, 0, -1):
                src = Path(f"{self.filepath}.{idx}")
                if src.exists():
                    src.replace(Path(f"{self.filepath}.{idx + 1}"))
            if self.filepath.exists():
                self.filepath.replace(Path(f"{self.filepath}.1"))
        self._open()

    def writerow(self, row: dict) -> None:
        if self.max_bytes > 0 and self._file.tell() >= self.max_bytes:
            self._rotate()
        self._writer.writerow(row)
        self._file.flush()

    def close(self) -> None:
        if self._file and not self._file.closed:
            self._file.flush()
            self._file.close()

    def __enter__(self) -> "RotatingCsvWriter":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()


class ContinuousIperfLogger:
    """Runs iperf3 probes in a loop with graceful shutdown and CSV rotation."""

    FIELDNAMES = [
        "timestamp_utc",
        "server_ip",
        "direction",
        "protocol",
        "sent_mbps",
        "received_mbps",
        "retransmits",
        "lost_packets",
        "lost_percent",
        "jitter_ms",
    ]

    def __init__(
        self,
        server_ip: str,
        output_csv: Path,
        port: int = 5201,
        interval_sec: float = 10.0,
        duration: int = 10,
        omit_seconds: int = 1,
        reverse: bool = False,
        udp: bool = False,
        target_bitrate: str | None = None,
        max_bytes: int = 5 * 1024 * 1024,
        backup_count: int = 5,
    ) -> None:
        self.server_ip = server_ip
        self.output_csv = output_csv
        self.port = port
        self.interval_sec = interval_sec
        self.duration = duration
        self.omit_seconds = omit_seconds
        self.reverse = reverse
        self.udp = udp
        self.target_bitrate = target_bitrate
        self.max_bytes = max_bytes
        self.backup_count = backup_count

        self.stop_event = threading.Event()
        self._proc_lock = threading.Lock()
        self._active_proc: subprocess.Popen | None = None

    def request_shutdown(self, signum: int, _frame) -> None:
        sig_name = signal.Signals(signum).name
        print(f"\nReceived {sig_name}; shutting down gracefully...")
        self.stop_event.set()
        with self._proc_lock:
            if self._active_proc and self._active_proc.poll() is None:
                self._active_proc.terminate()

    def _run_once(self) -> dict | None:
        cmd = [
            "iperf3",
            "-c",
            self.server_ip,
            "-p",
            str(self.port),
            "-t",
            str(self.duration),
            "-J",
        ]
        if self.omit_seconds > 0:
            cmd.extend(["-O", str(self.omit_seconds)])
        if self.reverse:
            cmd.append("-R")
        if self.udp:
            cmd.append("-u")
        if self.target_bitrate:
            cmd.extend(["-b", self.target_bitrate])

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        with self._proc_lock:
            self._active_proc = proc

        try:
            stdout, stderr = proc.communicate(timeout=self.duration + 20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise RuntimeError("iperf3 timed out")
        finally:
            with self._proc_lock:
                self._active_proc = None

        if self.stop_event.is_set():
            return None

        if proc.returncode != 0:
            detail = (stderr or stdout).strip()
            raise RuntimeError(f"iperf3 exited with code {proc.returncode}: {detail}")

        data = json.loads(stdout)
        if "error" in data:
            raise RuntimeError(f"iperf3 error: {data['error']}")
        return data

    def _extract_row(self, data: dict) -> dict:
        end = data.get("end", {})
        sum_sent = end.get("sum_sent") or end.get("sum") or {}
        sum_recv = end.get("sum_received") or end.get("sum") or {}

        sent_bps = float(sum_sent.get("bits_per_second", 0.0))
        recv_bps = float(sum_recv.get("bits_per_second", 0.0))

        return {
            "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "server_ip": self.server_ip,
            "direction": "reverse_server_to_client" if self.reverse else "forward_client_to_server",
            "protocol": "UDP" if self.udp else "TCP",
            "sent_mbps": round(sent_bps / 1e6, 3),
            "received_mbps": round(recv_bps / 1e6, 3),
            "retransmits": sum_sent.get("retransmits", ""),
            "lost_packets": sum_recv.get("lost_packets", ""),
            "lost_percent": sum_recv.get("lost_percent", ""),
            "jitter_ms": sum_recv.get("jitter_ms", ""),
        }

    def run(self) -> None:
        signal.signal(signal.SIGINT, self.request_shutdown)
        signal.signal(signal.SIGTERM, self.request_shutdown)

        sample_num = 0
        print(f"Logging iperf3 bandwidth to {self.output_csv} (Ctrl+C to stop)...")

        with RotatingCsvWriter(
            filepath=self.output_csv,
            fieldnames=self.FIELDNAMES,
            max_bytes=self.max_bytes,
            backup_count=self.backup_count,
        ) as writer:
            while not self.stop_event.is_set():
                sample_num += 1
                try:
                    raw = self._run_once()
                    if raw is not None:
                        row = self._extract_row(raw)
                        writer.writerow(row)
                        print(
                            f"[#{sample_num}] {row['timestamp_utc']} | "
                            f"sent={row['sent_mbps']} Mbps | recv={row['received_mbps']} Mbps"
                        )
                except Exception as exc:
                    if not self.stop_event.is_set():
                        print(f"[#{sample_num}] Measurement error: {exc}")

                # Wait is immediately interrupted if SIGINT/SIGTERM arrives
                self.stop_event.wait(timeout=self.interval_sec)

        print("Log flushed and closed. Exit complete.")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Continuous iperf3 bandwidth logger")
    parser.add_argument("--server", required=True, help="Target iperf3 server IP or hostname")
    parser.add_argument("--port", type=int, default=5201, help="iperf3 server port")
    parser.add_argument("--output", type=Path, default=Path("logs/bandwidth.csv"), help="CSV output path")
    parser.add_argument("--interval", type=float, default=10.0, help="Seconds between tests")
    parser.add_argument("--duration", type=int, default=10, help="Seconds per iperf3 test")
    parser.add_argument("--omit", type=int, default=1, help="Initial seconds to omit (-O)")
    parser.add_argument("--reverse", action="store_true", help="Measure server-to-client (-R)")
    parser.add_argument("--udp", action="store_true", help="Use UDP instead of TCP (-u)")
    parser.add_argument("--bitrate", default=None, help="Target bitrate, e.g. 500M or 0")
    parser.add_argument("--max-mb", type=float, default=5.0, help="Max CSV file size in MB before rotation")
    parser.add_argument("--backups", type=int, default=5, help="Number of rotated backup files to keep")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    logger = ContinuousIperfLogger(
        server_ip=args.server,
        output_csv=args.output,
        port=args.port,
        interval_sec=args.interval,
        duration=args.duration,
        omit_seconds=args.omit,
        reverse=args.reverse,
        udp=args.udp,
        target_bitrate=args.bitrate,
        max_bytes=int(args.max_mb * 1024 * 1024),
        backup_count=args.backups,
    )
    logger.run()
