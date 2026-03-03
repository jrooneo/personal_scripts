import sys


def format_parms(s: str) -> str:
    return s.replace("!", " ")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: format_parms.py <string>")
        sys.exit(1)
    print(format_parms(sys.argv[1]))
