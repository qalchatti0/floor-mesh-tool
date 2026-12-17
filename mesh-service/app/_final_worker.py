"""One finalist build in its own process (used by tune.auto_tune): reads pickle (floor, Params) on stdin, writes the pickled mesh_floor result on stdout."""
import pickle
import sys


def main():
    real_out = sys.stdout.buffer
    sys.stdout = sys.stderr                      # anything the engine prints must not corrupt the result stream
    from .engine import mesh_floor
    floor, params = pickle.loads(sys.stdin.buffer.read())
    real_out.write(pickle.dumps(mesh_floor(floor, params), protocol=pickle.HIGHEST_PROTOCOL))
    real_out.flush()


if __name__ == "__main__":
    main()
