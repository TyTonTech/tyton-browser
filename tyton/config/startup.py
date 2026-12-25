# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

# What TyTon changes about the engine's built-in parts. The build applies this to the list
# of all parts (xpcom/components/gen_static_components.py), where each has a name.

# These no longer start by themselves. They still come when some code asks for them.
ON_REQUEST = {
    # Reports to Mozilla
    "@mozilla.org/base/telemetry-controller-content;1",  # started in every website's process
    "@mozilla.org/toolkit/crashmonitor;1",
    # Lists from Mozilla's servers that change what the engine does by itself
    "@mozilla.org/remote-permission-service;1",
    "@mozilla.org/EssentialDomainsRemoteSettings;1",
    "@mozilla.org/SimpleURIUnknownSchemesRemoteObserver;1",
    "@mozilla.org/purge-tracker-service;1",
    # Timers for updates. TyTon's Upkeep does what is needed once a day.
    "@mozilla.org/updates/timer-manager;1",
    "@mozilla.org/satchel/form-history-startup;1",
    # Options on the command line that TyTon doesn't have
    "@mozilla.org/devtools/startup-clh;1",
    "@mozilla.org/push/receive-push-messages-clh;1",
}

# These are gone. The engine does without them when it doesn't find them.
ABSENT = {
    "@mozilla.org/addons/integration;1",  # add-ons
    "@mozilla.org/addons/glean-daily-ping;1",
    "@mozilla.org/base/telemetry-startup;1",
    "@mozilla.org/fingerprinting-webcompat-service;1",
    "@mozilla.org/tracking-url-decoration-service;1",
    "@mozilla.org/toolkit/default-clh;1",  # TyTon's CommandLine opens the first window
}

# The engine has these on Windows alone.
ONLY_ON_WINDOWS = {
    "@mozilla.org/push/receive-push-messages-clh;1",
}

# Here a file of TyTon's does the work.
REPLACED = {
    "@mozilla.org/enterprisepolicies;1": (
        "resource://tyton/modules/NoPolicies.sys.mjs",
        "NoPolicies",
    ),
}


def apply(manifests):
    """Changes the entries in place, and stops the build if one of them has disappeared."""
    missing = ON_REQUEST | ABSENT | set(REPLACED)
    if buildconfig.substs["OS_TARGET"] != "WINNT":
        missing -= ONLY_ON_WINDOWS
    for manifest in manifests:
        for entry in list(manifest.get("Classes", [])):
            names = set(entry.get("contract_ids", []))
            missing -= names
            if names & ON_REQUEST:
                entry.pop("categories", None)
            if names & ABSENT:
                manifest["Classes"].remove(entry)
            for name in names & set(REPLACED):
                entry["esModule"], entry["constructor"] = REPLACED[name]
    if missing:
        raise Exception(
            "The engine has no such parts any more, see tyton/config/startup.py: "
            + ", ".join(sorted(missing))
        )
