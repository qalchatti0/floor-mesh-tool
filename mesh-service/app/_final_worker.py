"""A share of the auto_tune builds in its own process: reads pickle (floor, [Params], NEW_HARD_CHECKS) on stdin, writes the pickled list of mesh_floor results on stdout."""
import pickle
import sys


def main():
    real_out = sys.stdout.buffer
    sys.stdout = sys.stderr                      # anything the engine prints must not corrupt the result stream
    from .engine import mesh_floor
    from . import tune
    floor, params, tune.NEW_HARD_CHECKS = pickle.loads(sys.stdin.buffer.read())
    real_out.write(pickle.dumps([mesh_floor(floor, p) for p in params], protocol=pickle.HIGHEST_PROTOCOL))
    real_out.flush()


if __name__ == "__main__":
    main()
