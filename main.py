import time
from collector import ResourceCollector

def main():
    collector = ResourceCollector(interval=1.0, max_history=60)
    collector.start()

    try:
        print("Monitorisation started (Ctrl+C to stop)...")
        last_timestamp = None
        while True:
            latest = collector.get_latest()
            if latest and latest.timestamp != last_timestamp:
                last_timestamp = latest.timestamp
                print(
                    f"[{latest.timestamp.strftime('%H:%M:%S')}] "
                    f"CPU: {latest.cpu_percent:5.1f}% | "
                    f"RAM: {latest.memory_percent:5.1f}% ({latest.memory_used_gb} GB) | "
                    f"Disk: {latest.disk_percent:5.1f}% | "
                    f"Net: ->{latest.net_sent_kbps:6.1f} KB/s <-{latest.net_recv_kbps:6.1f} KB/s"
                )
            time.sleep(0.2)
    except KeyboardInterrupt:
        print("\nStoping monitorisation...")
    finally:
        collector.stop()
        print(f"Number of snapshots saved in memory: {len(collector.get_history())}")

if __name__ == "__main__":
    main()