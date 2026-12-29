import { KEYWORDS, TYPES } from "../query/sqlColours";

/** DuckDB's SQL for Monaco. Its own SQL is that of SQL Server: AND and JOIN come out as operators, QUALIFY as a name. */
export const SQL_TOKENS = {
  defaultToken: "",
  tokenPostfix: ".sql",
  ignoreCase: true,
  unicode: true,
  keywords: [...KEYWORDS],
  types: [...TYPES],
  brackets: [
    { open: "[", close: "]", token: "delimiter.square" },
    { open: "(", close: ")", token: "delimiter.parenthesis" },
    { open: "{", close: "}", token: "delimiter.curly" },
  ],
  tokenizer: {
    root: [
      [/--.*$/, "comment"],
      [/\/\*/, "comment", "@comment"],
      [/\s+/, "white"],
      [/\$\$/, "string", "@dollars"],
      [/e'/, "string", "@escaped"],
      [/'/, "string", "@text"],
      [/"(?:[^"]|"")*"/, "identifier"],
      [/\$\w+/, "number"],
      [/\d[\d_]*(\.\d+)?(e[+-]?\d+)?\b/, "number"],
      // After a dot it is a column's or a table's name, whatever the word is.
      [/(\.)([\p{L}_][\p{L}\p{N}_]*)/u, ["delimiter", "identifier"]],
      [/[\p{L}_][\p{L}\p{N}_]*(?=\s*\()/u, { cases: { "@keywords": "keyword", "@default": "predefined" } }],
      [/[\p{L}_][\p{L}\p{N}_]*/u, { cases: { "@keywords": "keyword", "@types": "type", "@default": "identifier" } }],
      [/[[\](){}]/, "@brackets"],
      [/[;,.]/, "delimiter"],
      [/[<>=!%&+\-*/|~^:?]+/, "operator"],
    ],
    comment: [
      [/\/\*/, "comment", "@push"],
      [/\*\//, "comment", "@pop"],
      [/[^/*]+|./, "comment"],
    ],
    text: [
      [/''/, "string"],
      [/'/, "string", "@pop"],
      [/[^']+/, "string"],
    ],
    escaped: [
      [/\\.|''/, "string"],
      [/'/, "string", "@pop"],
      [/[^'\\]+|\\/, "string"],
    ],
    dollars: [
      [/\$\$/, "string", "@pop"],
      [/[^$]+|\$/, "string"],
    ],
  },
};
