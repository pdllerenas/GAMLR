from pathlib import Path
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

# Load active log plus any rotated backups (bandwidth.csv.1, .2, ...)
log_files = sorted(Path("logs").glob("bandwidth.csv*"))
df = pd.concat((pd.read_csv(f) for f in log_files), ignore_index=True)

df["timestamp_utc"] = pd.to_datetime(df["timestamp_utc"])
df = df.sort_values("timestamp_utc")

# Filter to a specific target node and direction if desired
subset = df[(df["server_ip"] == "127.0.0.1") & (df["direction"] == "forward_client_to_server")]
bw = subset["received_mbps"].dropna()

p5, p50, p95 = np.percentile(bw, [5, 50, 95])

fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))

# Left: Histogram + KDE (KDE requires at least 2 distinct values)
sns.histplot(bw, bins="auto", kde=bw.nunique() > 1, ax=axes[0], color="#2563eb")
axes[0].axvline(p5, color="#f59e0b", linestyle=":", label=f"p5: {p5:,.1f} Mbps")
axes[0].axvline(p50, color="#16a34a", linestyle="--", label=f"Median (p50): {p50:,.1f} Mbps")
axes[0].axvline(p95, color="#dc2626", linestyle=":", label=f"p95: {p95:,.1f} Mbps")
axes[0].set_title(f"Received Bandwidth Distribution (n={len(bw)})")
axes[0].set_xlabel("Received Bandwidth (Mbps)")
axes[0].set_ylabel("Sample Count")
axes[0].legend()

# Right: Empirical CDF
sns.ecdfplot(bw, ax=axes[1], color="#0f766e")
axes[1].set_title("Empirical CDF (Tail & Percentile View)")
axes[1].set_xlabel("Received Bandwidth (Mbps)")
axes[1].set_ylabel("Proportion of Samples")
axes[1].grid(True, linestyle="--", alpha=0.4)

plt.tight_layout()
plt.savefig("bandwidth_distribution.png", dpi=150)
plt.show()
