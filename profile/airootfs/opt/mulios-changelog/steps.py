STEPS = [
    {
        "scene": "welcome",
        "title": "Welcome to MuliOS",
        "description": [
            "This is release 26.12.20 stable.",
            "A short tour of what changed since 26.12.06 stable. Details and known limitations are in docs/release-notes/.",
        ],
    },
    {
        "scene": "installer",
        "title": "Profiles with previews",
        "description": [
            "Gaming, Code, AI, Study, Privacy and Casual remain one installer path. The profile page now reads mulios-profile preview and status JSON, so package, service, and scheduler details come from the schema.",
            "Custom is configured after installation with mulios-profile custom, not in the installer.",
        ],
    },
    {
        "scene": "update",
        "title": "MUpdate stays focused on system files",
        "description": [
            "MUpdate verifies its source, keeps a backup, and updates repository-owned files. It does not manage profile state or profile packages.",
            "Profile packages are installed with mulios-profile apply inside the target system when online; offline installs log the command to run after first boot.",
        ],
    },
    {
        "scene": "scheduler",
        "title": "sched_ext and GameMode hooks",
        "description": [
            "Gaming can select scx_lavd and desktop profiles can select scx_bpfland through scxctl when the optional sched_ext group is installed. Missing scxctl keeps the kernel default EEVDF scheduler.",
            "Gaming ships a GameMode start/end hook for scheduler switching; it uses best-effort scxctl and may ask for polkit authorization. Hardware behavior is UNTESTED.",
        ],
    },
    {
        "scene": "security",
        "title": "Clearer security reporting",
        "description": [
            "MShield remains compiled into the universal kernel and is selected by CONFIG_LSM. mulios-profile doctor reports its compiled scope floor, effective scope, and ignored below-floor boot requests.",
            "SELinux is compiled but not selected and no SELinux policy ships; it is not an integrated feature. MShield is an experimental ptrace-control LSM, not a general MAC or antivirus.",
        ],
    },
    {
        "scene": "kernel",
        "title": "One universal kernel",
        "description": [
            "The kernel preset remains linux-mulios with release 7.2.3-MULIOS. Workload profiles change validated runtime sysctl/sysfs settings and optional package/service manifests; they do not replace the kernel.",
            "Release notes map each change to a file or command and list known limitations, including NVIDIA Pascal legacy drivers, nvidia-open Turing+ support, and untested APU/handheld hardware.",
        ],
    },
    {
        "scene": "ready",
        "title": "You’re ready",
        "description": [
            "MuliOS is a community project. Bug reports, ideas and fixes are welcome at github.com/MuliOS-dev/MuliOS-Arch.",
            "Thank you for using MuliOS.",
            "This window removes itself when you close it.",
        ],
    },
]
