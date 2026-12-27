/*
 * The settings menu of a Linux kernel, for other programs. kernel.py links this with the kernel's
 * own parser (scripts/kconfig), so it understands every option of every version.
 *
 * Reads one command per line from stdin, and answers each with one line of JSON:
 *
 *   base FILE        reads a .config and remembers it as the default
 *   load FILE        reads a .config
 *   changed          the options that have another value than the last time this was asked
 *   write FILE       writes a complete .config
 *   info             the title and how many options there are
 *   page ID          what one menu shows. 0 is the first one
 *   index            every option and menu: [id, name, label, the id of the choice it belongs to or 0]
 *   items ID...      the same as in a page, and where they are
 *   values NAME...   the value of options, null when there is no such option
 *   help ID          the explanation
 *
 * It only uses functions that were there long ago too (tried from Linux 5.15). Everything else is done in kernel.py.
 */

#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "lkc.h"

struct option {
	struct symbol *sym;
	char *base;     /* The default, or NULL when the option wasn't there */
	char *last;
};

static FILE *out;
static struct menu **menus;     /* The number of a menu is its place in here */
static struct place { struct menu *menu; int id; } *places;     /* The same, sorted */
static struct option *options;
static int n_menus, n_options;

static void *need(void *memory)
{
	if (!memory) {
		fputs("There is no memory left\n", stderr);
		exit(1);
	}
	return memory;
}

/* ---- JSON ---- */

/* How many bytes the letter at s has, or 0 when it isn't UTF-8 */
static int letter(const unsigned char *s)
{
	int more = *s < 0x80 ? 0 : *s >= 0xc2 && *s < 0xe0 ? 1 : *s >= 0xe0 && *s < 0xf0 ? 2 : *s >= 0xf0 && *s < 0xf5 ? 3 : -1;
	int i;

	for (i = 1; i <= more; i++)
		if ((s[i] & 0xc0) != 0x80)
			return 0;
	if ((*s == 0xe0 && s[1] < 0xa0) || (*s == 0xed && s[1] > 0x9f) || (*s == 0xf0 && s[1] < 0x90) || (*s == 0xf4 && s[1] > 0x8f))
		return 0;
	return more + 1;
}

/* Without the quotes around it */
static void put_part(const char *text)
{
	const unsigned char *s = (const unsigned char *)(text ? text : "");
	int size;

	while (*s) {
		size = letter(s);
		if (*s == '"' || *s == '\\')
			fprintf(out, "\\%c", *s);
		else if (*s < 32 || !size)  /* An odd byte is most likely from an old file in Latin-1 */
			fprintf(out, "\\u%04x", *s);
		else
			fwrite(s, 1, size, out);
		s += size ? size : 1;
	}
}

static void put(const char *text)
{
	putc('"', out);
	put_part(text);
	putc('"', out);
}

static void put_or_null(const char *text)
{
	if (text)
		put(text);
	else
		fputs("null", out);
}

/* ---- Finding things ---- */

static struct menu *menu_after(struct menu *menu)
{
	if (menu->list)
		return menu->list;
	while (menu && !menu->next)
		menu = menu->parent;
	return menu ? menu->next : NULL;
}

static int by_place(const void *a, const void *b)
{
	const char *one = (const char *)((const struct place *)a)->menu, *other = (const char *)((const struct place *)b)->menu;

	return (one > other) - (one < other);
}

static int by_symbol(const void *a, const void *b)
{
	const char *one = (const char *)((const struct option *)a)->sym, *other = (const char *)((const struct option *)b)->sym;

	return (one > other) - (one < other);
}

static void find_everything(void)
{
	struct menu *menu;
	int i, n = 0;

	for (menu = &rootmenu; menu; menu = menu_after(menu))
		n_menus++;
	menus = need(calloc(n_menus, sizeof(*menus)));
	places = need(calloc(n_menus, sizeof(*places)));
	options = need(calloc(n_menus, sizeof(*options)));
	for (i = 0, menu = &rootmenu; menu; menu = menu_after(menu), i++) {
		menus[i] = places[i].menu = menu;
		places[i].id = i;
		if (menu->sym && menu->sym->name)
			options[n++].sym = menu->sym;
	}
	qsort(places, n_menus, sizeof(*places), by_place);
	qsort(options, n, sizeof(*options), by_symbol);
	for (i = 0; i < n; i++)  /* An option can be in the menu more than once */
		if (!n_options || options[n_options - 1].sym != options[i].sym)
			options[n_options++].sym = options[i].sym;
}

static int id_of(struct menu *menu)
{
	struct place wanted = { menu, 0 }, *found = bsearch(&wanted, places, n_menus, sizeof(*places), by_place);

	return found ? found->id : 0;
}

static struct option *option_of(struct symbol *sym)
{
	struct option wanted = { sym, NULL, NULL };

	return bsearch(&wanted, options, n_options, sizeof(*options), by_symbol);
}

static bool is_choice(struct menu *menu)
{
	return menu->sym && sym_is_choice(menu->sym);
}

static bool is_page(struct menu *menu)
{
	return menu == &rootmenu || (menu->prompt && menu->prompt->type == P_MENU);
}

static bool on_off(struct symbol *sym)
{
	enum symbol_type type = sym_get_type(sym);

	return type == S_BOOLEAN || type == S_TRISTATE;
}

static const char *value_of(struct symbol *sym)
{
	sym_calc_value(sym);
	return sym_get_string_value(sym);
}

/* The option has its own line in the menu now, so the file it was read from says what it is */
static bool can_be_set(struct symbol *sym)
{
	sym_calc_value(sym);
	return sym->visible != no;
}

static const char *default_of(struct symbol *sym)
{
	struct option *option = option_of(sym);

	return option && option->base ? option->base : sym_get_string_default(sym);
}

/* ---- Why an option can't be changed ---- */

static const char *label_of(struct symbol *sym)
{
	struct property *prop;

	for_all_prompts(sym, prop)
		if (prop->text)
			return prop->text;
	return NULL;
}

static void put_expression(struct expr *e, bool labels, int before)
{
	const char *text;

	switch (e->type) {
	case E_SYMBOL:
		text = e->left.sym->name ? e->left.sym->name : "a choice";
		if (e->left.sym->flags & SYMBOL_CONST)
			fputs("something that isn't available here", out);
		else if (labels && label_of(e->left.sym)) {
			put_part(label_of(e->left.sym));
			fputs(" (", out);
			put_part(text);
			putc(')', out);
		} else
			put_part(text);
		break;
	case E_NOT:
		fputs("not ", out);
		put_expression(e->left.expr, false, E_NOT);
		break;
	case E_OR:
	case E_AND:
		if (before != E_NONE && before != (int)e->type)
			putc('(', out);
		put_expression(e->left.expr, false, e->type);
		fputs(e->type == E_OR ? " or " : " and ", out);
		put_expression(e->right.expr, false, e->type);
		if (before != E_NONE && before != (int)e->type)
			putc(')', out);
		break;
	case E_EQUAL: case E_UNEQUAL: case E_LTH: case E_LEQ: case E_GTH: case E_GEQ:
		put_part(e->left.sym->name);
		fputs(e->type == E_EQUAL ? " = " : e->type == E_UNEQUAL ? " != " : e->type == E_LTH ? " < " :
		      e->type == E_LEQ ? " <= " : e->type == E_GTH ? " > " : " >= ", out);
		put_part(e->right.sym->name);
		break;
	default:
		fputs("something else", out);
	}
}

/* The parts of "A and B and C" that have this value or less */
static int put_missing(struct expr *e, tristate value, int n)
{
	if (!e || expr_calc_value(e) > value)
		return n;
	if (e->type == E_AND)
		return put_missing(e->right.expr, value, put_missing(e->left.expr, value, n));
	if (n)
		fputs(", ", out);
	put_expression(e, true, E_NONE);
	return n + 1;
}

static void put_needs(struct menu *menu, bool also_for_yes)
{
	tristate visible;

	putc('"', out);
	if (menu->prompt) {
		visible = menu->prompt->visible.expr ? expr_calc_value(menu->prompt->visible.expr) : yes;
		if (visible == no || (visible == mod && also_for_yes))
			put_missing(menu->prompt->visible.expr, visible, 0);
	}
	putc('"', out);
}

/* The options that switched this one on */
static int put_selecting(struct expr *e, tristate value, int n)
{
	if (!e || expr_calc_value(e) < value)
		return n;
	if (e->type == E_OR)
		return put_selecting(e->right.expr, value, put_selecting(e->left.expr, value, n));
	while (e->type == E_AND)
		e = e->left.expr;
	if (e->type != E_SYMBOL || !e->left.sym->name || e->left.sym->flags & SYMBOL_CONST)
		return n;
	if (n < 8)
		fprintf(out, "%s%s", n ? ", " : "", e->left.sym->name);
	return n + 1;
}

/* ---- What the menu shows ---- */

static void put_path(struct menu *menu)
{
	if (menu != &rootmenu) {
		for (menu = menu->parent; menu && !is_page(menu); )
			menu = menu->parent;
		if (menu && menu != &rootmenu) {
			put_path(menu);
			putc(',', out);
		}
	}
	fprintf(out, "{\"id\":%d,\"title\":", menu ? id_of(menu) : 0);
	put(menu_get_prompt(menu ? menu : &rootmenu));
	putc('}', out);
}

static void put_item(struct menu *menu, int depth, bool path);

static void put_option(struct menu *menu)
{
	struct symbol *sym = menu->sym;
	struct property *range;
	const char *name[] = { "n", "m", "y" }, *value = value_of(sym);
	bool locked = !sym_is_changeable(sym) || !menu_is_visible(menu), first = true;
	tristate i;

	fputs("\"option\",\"type\":", out);
	put(sym_get_type(sym) == S_INT ? "int" : sym_type_name(sym_get_type(sym)));
	fputs(",\"name\":", out);
	put(sym->name);
	fputs(",\"value\":", out);
	put(value);
	fputs(",\"default\":", out);
	put(default_of(sym));
	fprintf(out, ",\"locked\":%s,\"by\":\"", locked ? "true" : "false");
	if (locked && on_off(sym) && sym->rev_dep.tri != no)
		put_selecting(sym->rev_dep.expr, sym->rev_dep.tri, 0);
	fputs("\",\"allowed\":[", out);
	if (on_off(sym))
		for (i = no; i <= yes; i++)
			/* One of a choice can't be switched off, only another one on */
			if (locked ? !strcmp(name[i], value) : sym_tristate_within_range(sym, i) && (i != no || !is_choice(menu->parent))) {
				fprintf(out, "%s\"%s\"", first ? "" : ",", name[i]);
				first = false;
			}
	fputs("],\"range\":", out);
	range = on_off(sym) ? NULL : sym_get_range_prop(sym);
	if (range) {
		putc('[', out);
		put(value_of(range->expr->left.sym));
		putc(',', out);
		put(value_of(range->expr->right.sym));
		putc(']', out);
	} else
		fputs("null", out);
}

static void put_choice(struct menu *menu)
{
	struct menu *child;
	const char *value = "", *normal = "";
	int n = 0;

	fputs("\"choice\",\"type\":null,\"name\":null,\"by\":\"\",\"allowed\":[],\"range\":null,\"options\":[", out);
	for (child = menu->list; child; child = child->next) {
		if (!child->sym || !menu_is_visible(child))
			continue;
		if (!strcmp(value_of(child->sym), "y"))
			value = child->sym->name;
		if (!strcmp(default_of(child->sym), "y"))
			normal = child->sym->name;
		if (n++)
			putc(',', out);
		put_item(child, 0, false);
	}
	fputs("],\"value\":", out);
	put(value);
	fputs(",\"default\":", out);
	put(normal);
	fprintf(out, ",\"locked\":%s", n > 1 && menu_is_visible(menu) ? "false" : "true");
}

static void put_item(struct menu *menu, int depth, bool path)
{
	fprintf(out, "{\"id\":%d,\"depth\":%d,\"page\":%s,\"label\":", id_of(menu), depth, is_page(menu) ? "true" : "false");
	put(menu_get_prompt(menu));
	fputs(",\"kind\":", out);
	if (is_choice(menu))
		put_choice(menu);
	else if (menu->sym)
		put_option(menu);
	else
		fprintf(out, "\"%s\",\"type\":null,\"name\":null,\"value\":null,\"default\":null,\"allowed\":[],\"range\":null,\"locked\":%s,\"by\":\"\"",
			is_page(menu) ? "menu" : "text", menu_is_visible(menu) ? "false" : "true");
	fputs(",\"needs\":", out);
	put_needs(menu, false);
	if (path) {
		fputs(",\"path\":[", out);
		put_path(menu);
		putc(']', out);
	}
	putc('}', out);
}

/* The same lines, in the same order, as "make menuconfig" */
static int put_page(struct menu *menu, int depth, int n)
{
	struct menu *child, *below;

	for (child = menu->list; child; child = child->next) {
		if (!menu_is_visible(child) || (is_page(child) && !child->sym && menu_is_empty(child)))
			continue;
		if (n++)
			putc(',', out);
		put_item(child, depth, false);
		if (is_choice(child)) {
			for (below = child->list; below; below = below->next)
				if (below->sym && menu_is_visible(below) && !strcmp(value_of(below->sym), "y"))
					n = put_page(below, depth + 1, n);
		} else if (!is_page(child))
			n = put_page(child, depth + 1, n);
	}
	return n;
}

/* ---- The commands ---- */

static void remember(char **place, const char *value)
{
	free(*place);
	*place = value ? need(strdup(value)) : NULL;
}

static void load(const char *file, bool base)
{
	int i;

	if (conf_read(file)) {
		fputs("{\"error\":\"read\"}", out);
		return;
	}
	for (i = 0; base && i < n_options; i++)
		remember(&options[i].base, can_be_set(options[i].sym) ? value_of(options[i].sym) : NULL);
	fputs("{}", out);
}

static void changed(void)
{
	const char *value;
	int i, n = 0;

	putc('[', out);
	for (i = 0; i < n_options; i++) {
		value = value_of(options[i].sym);
		if (options[i].last && strcmp(options[i].last, value) && label_of(options[i].sym)) {
			if (n++)
				putc(',', out);
			put(options[i].sym->name);
		}
		remember(&options[i].last, value);
	}
	putc(']', out);
}

static void info(void)
{
	int i, all = 0, visible = 0;

	for (i = 1; i < n_menus; i++)
		if (menus[i]->sym && menus[i]->sym->name && menu_has_prompt(menus[i])) {
			all++;
			visible += menu_is_visible(menus[i]);
		}
	fprintf(out, "{\"options\":%d,\"visible\":%d,\"title\":", all, visible);
	put(menu_get_prompt(&rootmenu));
	putc('}', out);
}

static void list_all(void)
{
	int i, n = 0;

	putc('[', out);
	for (i = 1; i < n_menus; i++) {
		if (!menu_has_prompt(menus[i]) || (!menus[i]->sym && !is_page(menus[i])))
			continue;
		fprintf(out, "%s[%d,", n++ ? "," : "", i);
		put_or_null(menus[i]->sym ? menus[i]->sym->name : NULL);
		putc(',', out);
		put(menu_get_prompt(menus[i]));
		fprintf(out, ",%d]", menus[i]->parent && is_choice(menus[i]->parent) ? id_of(menus[i]->parent) : 0);
	}
	putc(']', out);
}

static struct menu *wanted(const char *number)
{
	char *end;
	long id = strtol(number, &end, 10);

	return number != end && !*end && id >= 0 && id < n_menus ? menus[id] : NULL;
}

static void answer(char *line)
{
	char *word = strsep(&line, " ");
	struct menu *menu;
	struct symbol *sym;
	int n = 0;

	if (!strcmp(word, "base") && line)
		load(line, true);
	else if (!strcmp(word, "load") && line)
		load(line, false);
	else if (!strcmp(word, "write") && line)
		fputs(conf_write(line) ? "{\"error\":\"write\"}" : "{}", out);
	else if (!strcmp(word, "changed"))
		changed();
	else if (!strcmp(word, "info"))
		info();
	else if (!strcmp(word, "index"))
		list_all();
	else if (!strcmp(word, "page") && line && (menu = wanted(line)) && is_page(menu)) {
		fprintf(out, "{\"id\":%d,\"title\":", id_of(menu));
		put(menu_get_prompt(menu));
		fputs(",\"path\":[", out);
		if (menu != &rootmenu)
			put_path(menu);
		fputs("],\"items\":[", out);
		put_page(menu, 0, 0);
		fputs("]}", out);
	} else if (!strcmp(word, "items")) {
		putc('[', out);
		while ((word = strsep(&line, " ")))
			if ((menu = wanted(word)) && menu_has_prompt(menu)) {
				if (n++)
					putc(',', out);
				put_item(menu, 0, true);
			}
		putc(']', out);
	} else if (!strcmp(word, "values")) {
		putc('{', out);
		while ((word = strsep(&line, " "))) {
			sym = sym_find(word);
			if (n++)
				putc(',', out);
			put(word);
			putc(':', out);
			put_or_null(sym && option_of(sym) ? value_of(sym) : NULL);
		}
		putc('}', out);
	} else if (!strcmp(word, "help") && line && (menu = wanted(line)) && menu_has_prompt(menu)) {
		fputs("{\"text\":", out);
		put(menu->help);
		fputs(",\"needs\":", out);
		put_needs(menu, true);
		putc('}', out);
	} else
		fputs("{\"error\":\"unknown\"}", out);
}

int main(int argc, char **argv)
{
	char *line = NULL;
	size_t size = 0;
	ssize_t length;

	if (argc != 2)
		return 2;
	/* The parser prints messages, which mustn't get between the answers */
	out = need(fdopen(dup(1), "w"));
	dup2(2, 1);
	conf_parse(argv[1]);
	find_everything();
	fputs("{\"ready\":true}\n", out);
	fflush(out);
	while ((length = getline(&line, &size, stdin)) > 0) {
		if (line[length - 1] == '\n')
			line[length - 1] = 0;
		answer(line);
		putc('\n', out);
		fflush(out);
	}
	return 0;
}
