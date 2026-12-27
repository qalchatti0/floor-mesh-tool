"""A share of the auto_tune jobs in its own process: reads pickle (jobs, NEW_HARD_CHECKS) on stdin, writes the pickled list of their results on stdout (tune._do)."""
import pickle
import sys


def main():
    real_out = sys.stdout.buffer
    sys.stdout = sys.stderr                      # anything the engine prints must not corrupt the result stream
    from . import tune
    jobs, tune.NEW_HARD_CHECKS = pickle.loads(sys.stdin.buffer.read())
    real_out.write(pickle.dumps([tune._do(j) for j in jobs], protocol=pickle.HIGHEST_PROTOCOL))
    real_out.flush()


if __name__ == "__main__":
    main()
