export type SkillOption = { name: string; description: string; path: string; conflict: boolean; user_invocable: boolean };

export function slashQueryAt(text: string, caret: number): string | null {
  const match = text.slice(0, caret).match(/(?:^|\s)\/([a-z0-9-]*)$/);
  return match && (caret === text.length || /\s/.test(text[caret])) ? match[1] : null;
}

export function matchingSkills<T extends SkillOption>(skills: T[], query: string): T[] {
  return skills.filter((skill) => !skill.conflict && skill.user_invocable !== false && skill.name.startsWith(query));
}

export function matchingCommands(text: string, query: string): string[] {
  return text.trim() === `/${query}` && "compact".startsWith(query) ? ["compact"] : [];
}

export function insertSkill(text: string, caret: number, query: string, name: string) {
  const start = caret - query.length - 1;
  const suffix = text.slice(caret);
  const separator = suffix && /\s/.test(suffix[0]) ? "" : " ";
  return { text: `${text.slice(0, start)}/${name}${separator}${suffix}`, caret: start + name.length + 1 + separator.length };
}
