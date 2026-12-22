const js = require("@eslint/js");
const ts = require("typescript-eslint");
const hooks = require("eslint-plugin-react-hooks");

module.exports = [
  { ignores: ["dist/"] },
  js.configs.recommended,
  ...ts.configs.recommended,
  {
    files: ["src/**/*.{ts,tsx}"],
    plugins: { "react-hooks": hooks },
    rules: {
      ...hooks.configs.recommended.rules,
      "@typescript-eslint/no-explicit-any": "error",
    },
  },
];