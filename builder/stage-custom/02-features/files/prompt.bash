# shellcheck shell=bash
# A clear prompt: who and where you are, the folder, the git branch, and whether the
# last command worked. It starts no other programs, so it is quick on every Pi.

__pi_prompt() {
	local status=$? dir=$PWD git head
	__pi_error='' __pi_arrow=$'\e[1;32m' __pi_branch=''
	((status == 0)) || __pi_error=" $status" __pi_arrow=$'\e[1;31m'

	while [[ -n $dir && ! -e $dir/.git ]]; do dir=${dir%/*}; done
	if [[ -n $dir ]]; then
		git=$dir/.git
		# In a worktree or submodule, .git is a file that says where the real folder is
		if [[ -f $git ]] && read -r head < "$git"; then
			git=${head#gitdir: }
			[[ $git == /* ]] || git=$dir/$git
		fi
		if [[ -r $git/HEAD ]] && read -r head < "$git/HEAD"; then
			case $head in
				ref:*) __pi_branch=" (${head#ref: refs/heads/})" ;;
				*) __pi_branch=" (${head:0:7})" ;;
			esac
		fi
	fi
	return $status
}

if [[ $- == *i* && $TERM != dumb ]]; then
	# The screen connected to the Pi can't draw every symbol
	__pi_symbol='❯'
	[[ $TERM != linux && ${LC_ALL:-${LC_CTYPE:-$LANG}} == *[Uu][Tt][Ff]* ]] || __pi_symbol='>'
	PROMPT_COMMAND=(__pi_prompt "${PROMPT_COMMAND[@]}")
	PROMPT_DIRTRIM=4
	# shellcheck disable=SC2154 # Set by .bashrc
	# Bash fills in the variables every time, and never runs what is in them
	PS1='${debian_chroot:+($debian_chroot)}\[\e[1;32m\]\u@\h\[\e[0m\] \[\e[1;34m\]\w\[\e[0;35m\]${__pi_branch}'
	PS1+='\[\e[1;31m\]${__pi_error}\[\e[0m\]\[${__pi_arrow}\] ${__pi_symbol}\[\e[0m\] '
	case $TERM in
		xterm* | rxvt* | tmux* | screen*) PS1='\[\e]0;\u@\h: \w\a\]'$PS1 ;;
	esac
fi
