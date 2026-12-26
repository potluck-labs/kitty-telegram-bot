export default {
  extends: ["@commitlint/config-conventional"],
  // The defaults let `fixup!` and `Revert "..."` pass. scripts/lint_commits.sh skips merge commits.
  defaultIgnores: false,
};
