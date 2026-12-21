# {octicon}`desktop-download` Binaries

All standalone executables published by this repository, one row per binary, newest release first. The version links to its GitHub release, the platform to the direct binary download, and the VirusTotal cell to the file's public analysis.

Compiled Python binaries are regularly flagged by heuristic antivirus engines, so every release is submitted to [VirusTotal](https://www.virustotal.com/): this seeds vendor databases with the new signatures and keeps false positives in check. The VirusTotal cell tracks those false positives: a green check marks binaries no engine flags, and flagged binaries show the share of engine verdicts flagging them, snapshotted minutes after publication and before false-positive reports get processed. The live analysis behind the link supersedes it.

## Development builds

Fresh binaries are compiled by the [release workflow](https://github.com/kdeldycke/meta-package-manager/actions/workflows/release.yaml). A push to the default branch only rebuilds the `linux-arm64` binary, as a canary. Every target is compiled on release commits, on the weekly Monday schedule, and on manual dispatch, so a given platform is at most a week behind. See the [repomatic Nuitka page](https://repomatic.net/nuitka#build-cadence) for the full cadence. To try the latest development build: open the most recent successful run covering your platform and download its artifact (a GitHub account is required, and the binary comes wrapped in a zip). The same builds are also attached to a rolling dev pre-release, a draft only visible to repository maintainers.

<!-- binaries-chart -->

## VirusTotal detections

Share of antivirus engine verdicts flagging the binaries of each release, at scan time. Colors follow the catalog shields: green for zero detections, amber below 10%, red from there up.

```{raw} html
<div style="height: 320px;"><canvas id="vt-trend"></canvas></div>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.5.0/dist/chart.umd.min.js" integrity="sha384-XcdcwHqIPULERb2yDEM4R0XaQKU3YnDsrTmjACBZyfdVVqjh6xQ4/DCMd7XLcA6Y" crossorigin="anonymous"></script>
<script>
const VT_TREND = [{"date": "2026-05-04", "flagged": 30, "pct": 7.8, "tag": "v6.4.1", "total": 384}, {"date": "2026-05-11", "flagged": 26, "pct": 7.9, "tag": "v6.4.2", "total": 328}, {"date": "2026-05-11", "flagged": 30, "pct": 7.7, "tag": "v6.4.3", "total": 390}, {"date": "2026-05-25", "flagged": 5, "pct": 1.4, "tag": "v6.5.0", "total": 367}, {"date": "2026-05-28", "flagged": 10, "pct": 2.6, "tag": "v6.5.1", "total": 387}, {"date": "2026-06-17", "flagged": 23, "pct": 6.2, "tag": "v6.6.0", "total": 371}, {"date": "2026-06-26", "flagged": 16, "pct": 4.2, "tag": "v7.0.0", "total": 382}, {"date": "2026-06-27", "flagged": 15, "pct": 3.9, "tag": "v7.0.1", "total": 388}, {"date": "2026-07-07", "flagged": 15, "pct": 4.0, "tag": "v7.1.0", "total": 374}, {"date": "2026-07-09", "flagged": 20, "pct": 5.3, "tag": "v7.2.0", "total": 377}, {"date": "2026-07-17", "flagged": 20, "pct": 5.2, "tag": "v7.3.0", "total": 384}, {"date": "2026-07-25", "flagged": 24, "pct": 6.2, "tag": "v7.4.0", "total": 384}, {"date": "2026-07-28", "flagged": 25, "pct": 6.5, "tag": "v7.4.1", "total": 382}, {"date": "2026-08-03", "flagged": 20, "pct": 5.3, "tag": "v7.5.0", "total": 375}, {"date": "2026-08-10", "flagged": 19, "pct": 4.9, "tag": "v7.6.0", "total": 385}, {"date": "2026-08-11", "flagged": 17, "pct": 4.4, "tag": "v7.6.1", "total": 385}, {"date": "2026-09-20", "flagged": 20, "pct": 5.2, "tag": "v8.0.0", "total": 388}, {"date": "2026-09-23", "flagged": 18, "pct": 4.6, "tag": "v8.0.1", "total": 390}, {"date": "2026-09-28", "flagged": 21, "pct": 5.4, "tag": "v8.0.2", "total": 391}, {"date": "2026-10-04", "flagged": 14, "pct": 3.6, "tag": "v8.1.0", "total": 391}, {"date": "2026-10-09", "flagged": 1, "pct": 0.3, "tag": "v8.1.1", "total": 315}, {"date": "2026-10-12", "flagged": 21, "pct": 5.5, "tag": "v8.1.2", "total": 381}, {"date": "2026-10-25", "flagged": 21, "pct": 5.5, "tag": "v8.2.0", "total": 382}, {"date": "2026-11-09", "flagged": 8, "pct": 2.1, "tag": "v8.3.0", "total": 390}, {"date": "2026-11-21", "flagged": 10, "pct": 2.6, "tag": "v8.3.1", "total": 389}, {"date": "2026-12-21", "flagged": 12, "pct": 3.1, "tag": "v8.4.0", "total": 388}];
const VT_DANGER_PCT = 10;
const vtCss = getComputedStyle(document.documentElement);
const vtColor = (name, fallback) =>
    vtCss.getPropertyValue(name).trim() || fallback;
const vtTint = (p) => {
    if (p.pct === 0) { return vtColor("--sd-color-success", "#28a745"); }
    return p.pct >= VT_DANGER_PCT
        ? vtColor("--sd-color-danger", "#dc3545")
        : vtColor("--sd-color-warning", "#f0b37e");
};
new Chart(document.getElementById("vt-trend"), {
    type: "line",
    data: {
        datasets: [{
            data: VT_TREND.map((p) => ({x: Date.parse(p.date), y: p.pct})),
            borderColor: "#88888866",
            pointBackgroundColor: VT_TREND.map(vtTint),
            pointBorderColor: VT_TREND.map(vtTint),
            pointRadius: 4,
            tension: 0.2,
        }],
    },
    options: {
        maintainAspectRatio: false,
        plugins: {
            legend: {display: false},
            tooltip: {callbacks: {
                title: (items) => VT_TREND[items[0].dataIndex].tag,
                label: (item) => {
                    const p = VT_TREND[item.dataIndex];
                    return p.flagged + " / " + p.total
                        + " verdicts flagged (" + p.pct + "%)";
                },
            }},
        },
        scales: {
            x: {
                type: "linear",
                ticks: {
                    maxTicksLimit: 8,
                    callback: (value) =>
                        new Date(value).toISOString().slice(0, 10),
                },
            },
            y: {
                beginAtZero: true,
                title: {display: true, text: "Flagged verdicts (%)"},
            },
        },
    },
});
</script>
```

<!-- binaries-chart-end -->

## Catalog

The table is searchable and sortable on the documentation site; the raw data lives in [`binaries.csv`](assets/binaries.csv).

```{csv-table}
:file: assets/binaries.csv
:header-rows: 1
:class: sphinx-datatable
```

## ABI targets

What `file(1)` reports for each published binary:

```{code-block} shell-session
$ file ./meta-package-manager-*
./meta-package-manager-8.3.1-linux-arm64.bin:   ELF 64-bit LSB executable, ARM aarch64, version 1 (SYSV), dynamically linked, interpreter /lib/ld-linux-aarch64.so.1, BuildID[sha1]=00bf6f78fd00bf309a523559a4b2eb60f2211449, for GNU/Linux 3.7.0, stripped
./meta-package-manager-8.3.1-linux-x64.bin:     ELF 64-bit LSB executable, x86-64, version 1 (SYSV), dynamically linked, interpreter /lib64/ld-linux-x86-64.so.2, BuildID[sha1]=317584f55b005b487c2caaf6428c7d14b15b04b3, for GNU/Linux 3.2.0, stripped
./meta-package-manager-8.3.1-macos-arm64.bin:   Mach-O 64-bit executable arm64
./meta-package-manager-8.3.1-macos-x64.bin:     Mach-O 64-bit executable x86_64
./meta-package-manager-8.3.1-windows-arm64.exe: PE32+ executable (console) Aarch64, for MS Windows
./meta-package-manager-8.3.1-windows-x64.exe:   PE32+ executable (console) x86-64, for MS Windows
```

## Antivirus false positives on Windows binaries

Nuitka `--onefile` Windows x64 binaries are systematically flagged by antivirus engines on VirusTotal. This is a structural issue with the Nuitka compilation model, not a sign of actual malware.

### Why it happens

The generic mechanics (Nuitka `--onefile`'s "drop and execute from temp" pattern reads as a trojan dropper, and AV heuristics are poisoned by malware authors using Nuitka) are documented in [repomatic's false-positive playbook](https://repomatic.net/security#why-binaries-get-flagged). On top of that, `mpm` invokes external system commands (package managers), triggering behavioral rules for command-and-control activity.

### Typical detection profile

The [catalog above](#catalog) tracks the exact counts per release and platform. The recurring pattern: Linux binaries scan clean, macOS x64 sees an occasional ML false positive, macOS ARM64 picks up a couple of engines (Cynet, Microsoft ML, Avast/AVG), Windows ARM64 stays low (fewer ARM64 heuristics in AV engines), while **Windows x64 is heavily flagged** by heuristic and ML engines. The `.whl` and `.tar.gz` distributions scan clean (Python source, no Nuitka).

### Submitting false positive reports

After each release with high detections, submit false-positive reports to the major vendors. The [vendor portals, priority order, submission content, and long-term mitigations](https://repomatic.net/security#vendor-portals) are maintained upstream, and the `av-false-positive` skill generates the per-vendor submission files with all details pre-filled.

### Impact on Chocolatey

Chocolatey's moderation pipeline rejects any package flagged by more than 10 antivirus engines on VirusTotal ([chocolatey/home#395](https://github.com/chocolatey/home/issues/395#issuecomment-4378555157)). The Windows x64 binary sits well above that threshold (see the [catalog](#catalog)), so [submission `6.4.2`](https://community.chocolatey.org/packages/meta-package-manager/6.4.2) was rejected and automated publishing to the community repository has been removed from `release.yaml`. Reaching the cutoff would require either lowering the detection count through false-positive submissions (a moving target) or applying one of the [long-term mitigations](https://repomatic.net/security#long-term-mitigations).

### References

- Previous report: [#1157](https://github.com/kdeldycke/meta-package-manager/issues/1157)
