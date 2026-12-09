"""Static identity strings used to impersonate a Mac to Apple's GrandSlam service.

These mirror what AltServer / pypush send. Apple tracks some of these, so they are
kept stable and Mac-like. The volatile per-request machine data (X-Apple-I-MD*) comes
from the anisette server, not from here.
"""

# Sent as the GsService2 User-Agent.
GSA_USER_AGENT = "akd/1.0 CFNetwork/1408.0.4 Darwin/22.5.0"

# Identifies us as a specific Mac model + OS + AuthKit build (>= macOS 13.1 for ADP,
# and consistent with icloud.py / escrow / cloudkit).
GSA_CLIENT_INFO = (
    "<MacBookPro18,3> <Mac OS X;13.4.1;22F8> "
    "<com.apple.AuthKit/1 (com.apple.akd/1.0)>"
)

# Default anisette server (SideStore ecosystem). Override with ICP_ANISETTE_URL.
DEFAULT_ANISETTE_URL = "http://localhost:6969"

GSA_ENDPOINT = "https://gsa.apple.com/grandslam/GsService2"
