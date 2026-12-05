"""Maximum local attempt charges for the controller's closed executor set."""
from types import MappingProxyType

from run_evidence import DOMAINS


LOCAL_TARIFFS = MappingProxyType({
    name: 1 for name in (
        *DOMAINS, "support_case", "challenge_case", "audit", "finite_benchmark",
        *("reconcile." + domain for domain in DOMAINS),
    )
})


def maximum_local_charge(domain):
    maximum = LOCAL_TARIFFS.get(domain)
    if type(maximum) is not int or maximum <= 0:
        raise ValueError(f"No registered positive integer maximum charge for {domain!r}")
    return maximum


def check_pinned_charge(task):
    maximum = maximum_local_charge(task["domain"])
    if type(task["cost"]) is not int or task["cost"] != maximum:
        raise ValueError(f"Stored charge differs from registered maximum for {task['domain']!r}")
    return maximum
