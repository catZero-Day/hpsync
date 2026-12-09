import sys

_verbose = False


def set_verbose(value):
    global _verbose
    _verbose = value


def info(msg):
    print(msg)


def debug(msg):
    if _verbose:
        print(msg, file=sys.stderr)


def warn(msg):
    print(f"attention : {msg}", file=sys.stderr)
