// Stub claude for the mux mock: a process named claude (ps comm) whose child bash runs
// stub-claude.sh, so hooks climb one shell to a claude holding the pane's tty, as they
// do with the real one. STUB is the script's path, compiled in.
#include <signal.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <unistd.h>
int main(int argc, char **argv) {
	char **a = calloc(argc + 2, sizeof *a);
	a[0] = "bash";
	a[1] = STUB;
	for (int i = 1; i < argc; i++) a[i + 1] = argv[i];
	pid_t p = fork();
	if (p == 0) {
		execv("/bin/bash", a);
		_exit(127);
	}
	signal(SIGINT, SIG_IGN);
	int st;
	waitpid(p, &st, 0);
	return WIFEXITED(st) ? WEXITSTATUS(st) : 1;
}
