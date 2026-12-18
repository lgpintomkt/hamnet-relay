import os
import sys
import access
from . import issue, accept

def run():
    registry = access.Registry(os.environ["STATION_CONFIG"], "/var/lib/relay/owned/access.db")
    args = sys.argv[1:]
    if len(args) == 3 and args[0] == "issue":
        sys.stdout.buffer.write(issue(registry, args[1], args[2]))
    elif len(args) == 3 and args[0] == "import":
        accept(registry, args[1], sys.stdin.buffer.read(8193), args[2])
        print("Enrollment saved. Use the next authenticator code.")
    else:
        sys.exit("Expected issue or import.")

try:
    run()
except Exception as exc:
    sys.exit("Enrollment failed (" + type(exc).__name__ + "). Check approval, key, reference, expiry and fingerprint.")
