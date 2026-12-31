// What TypeScript does not see: hooks called in the wrong place or with an old value, and code that
// cannot mean what it says. Names nothing defines or uses are found by `npm run type-check`.
import js from "@eslint/js";
import hooks from "eslint-plugin-react-hooks";
import ts from "typescript-eslint";

export default [
  { ignores: ["dist/", "node_modules/", "public/", "test_screenshots/"] },
  { linterOptions: { reportUnusedDisableDirectives: "error" } },
  js.configs.recommended,
  {
    files: ["**/*.{js,jsx,ts,tsx}"],
    languageOptions: { parser: ts.parser, parserOptions: { ecmaFeatures: { jsx: true } } },
    plugins: { "react-hooks": hooks },
    rules: {
      "react-hooks/rules-of-hooks": "error",
      "react-hooks/exhaustive-deps": "error",
      "no-undef": "off",
      "no-control-regex": "off",
      "preserve-caught-error": "off",
      "no-empty": ["error", { allowEmptyCatch: true }],
      "no-unused-vars": "off",
      // React leaves a border without its color when a style that had both `border` and `borderColor` loses the second.
      "no-restricted-syntax": ["error", {
        selector: "Property[key.name=/^border(Top|Right|Bottom|Left)?(Color|Style|Width)$/]",
        message: "Write the whole border, such as border: \"1px solid red\". React blanks the color when only that is taken away.",
      }],
    },
  },
];
