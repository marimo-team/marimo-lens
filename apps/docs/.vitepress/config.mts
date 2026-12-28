import { compileMarimoPage } from "@marimo-team/mdx-marimo/node";
import { marimoVitePress } from "@marimo-team/mdx-marimo/vitepress";
import { execFileSync } from "node:child_process";
import { cpSync, mkdirSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitepress";
import llmstxt from "vitepress-plugin-llms";

import { localWheel } from "./local-wheel";

const repository = "https://github.com/marimo-team/marimo-lens";
const siteUrl = "https://marimo-team.github.io/marimo-lens/";
const description =
  "Lens lets you attach a note to any result in your marimo notebook and gives your agent access to the code, dependencies and earlier requests for that result.";
const socialImage = `${siteUrl}brand/marimo-lens-og.png`;
const baseName = process.env.BASE_PATH?.trim().replaceAll(/^\/+|\/+$/g, "");
const basePath = baseName ? `/${baseName}` : "";
const publicDir = fileURLToPath(new URL("../public", import.meta.url));
const repositoryRoot = fileURLToPath(new URL("../../..", import.meta.url));
const api = execFileSync("uv", ["run", "--frozen", "python", "apps/docs/api.py"], {
  cwd: repositoryRoot,
});
const favicon = import.meta.resolve("@marimo-lens/brand/images/marimo-lens-favicon.svg");
cpSync(new URL(".", favicon), `${publicDir}/brand`, { recursive: true });
cpSync(`${repositoryRoot}/examples/quickstart.py`, `${publicDir}/quickstart.py`);
mkdirSync(new URL("./cache/", import.meta.url), { recursive: true });
writeFileSync(new URL("./cache/api.md", import.meta.url), api);

const publicPath = (path: string): string => `${basePath}${path}`;
const { compile, plugin: localWheelPlugin } = localWheel((request) =>
  compileMarimoPage(request, { cacheDir: false, cwd: repositoryRoot, uvCommand: "uv" }),
);
const tailscaleUrl = process.env.PORTLESS_TAILSCALE_URL;
const devPort = process.env.PORT ? Number(process.env.PORT) : undefined;
// The plugin appends VitePress's base path when it builds Markdown URLs.
const llmsDomain = basePath ? new URL(siteUrl).origin : siteUrl.replace(/\/$/, "");
const llmsPlugins = llmstxt({
  customTemplateVariables: {
    description:
      "marimo-lens connects a selection on a marimo output to the cells and earlier requests behind it.",
  },
  domain: llmsDomain,
  excludeIndexPage: false,
});

const start = [
  { text: "Getting started", link: "/getting-started" },
  { text: "How Lens works", link: "/how-lens-works" },
];
const guides = [
  { text: "Select outputs", link: "/selections" },
  { text: "Review replies", link: "/replies" },
  { text: "Pair an agent", link: "/agent-connection" },
  { text: "Custom targets", link: "/custom-targets" },
  { text: "Lens in your own page", link: "/hosts" },
  { text: "Data and trust", link: "/data-and-trust" },
  { text: "Troubleshooting", link: "/troubleshooting" },
];
const reference = [
  { text: "Python API", link: "/api" },
  { text: "Agent workflow", link: "/agents" },
  { text: "Requests", link: "/reference/requests" },
  { text: "Request record", link: "/reference/record" },
  { text: "HTML attributes", link: "/reference/attributes" },
  { text: "Checks", link: "/reference/checks" },
  { text: "Command line", link: "/reference/cli" },
  { text: "Errors and limits", link: "/reference/errors" },
  { text: "Compatibility", link: "/compatibility" },
];
const activeIn = (pages: Array<{ link: string }>) =>
  `^(${pages.map(({ link }) => link).join("|")})$`;

export default defineConfig({
  base: basePath ? `${basePath}/` : "/",
  cleanUrls: true,
  description,
  head: [
    [
      "link",
      {
        href: publicPath("/brand/marimo-lens-favicon.svg"),
        rel: "icon",
        type: "image/svg+xml",
      },
    ],
    ["link", { href: publicPath("/brand/marimo-lens-square-light.png"), rel: "apple-touch-icon" }],
    ["meta", { property: "og:type", content: "website" }],
    ["meta", { property: "og:site_name", content: "marimo-lens" }],
    ["meta", { property: "og:image", content: socialImage }],
    ["meta", { property: "og:image:type", content: "image/png" }],
    ["meta", { property: "og:image:width", content: "2400" }],
    ["meta", { property: "og:image:height", content: "1260" }],
    [
      "meta",
      {
        property: "og:image:alt",
        content: "marimo-lens. Let your agent see what you see.",
      },
    ],
    ["meta", { name: "twitter:card", content: "summary_large_image" }],
    ["meta", { name: "twitter:image", content: socialImage }],
    ["meta", { name: "twitter:image:alt", content: "marimo-lens" }],
  ],
  markdown: {
    config(md) {
      // "**Select**" names the dock control. Rendered pages show it with the
      // dock's pointer icon; authored Markdown and generated text views stay plain.
      const renderStrongOpen =
        md.renderer.rules.strong_open ??
        ((tokens, index, options, _env, self) => self.renderToken(tokens, index, options));
      md.renderer.rules.strong_open = (tokens, index, options, env, self) => {
        const text = tokens[index + 1];
        const close = tokens[index + 2];
        if (text?.type === "text" && text.content === "Select" && close?.type === "strong_close") {
          tokens[index]?.attrJoin("class", "lens-select");
        }
        return renderStrongOpen(tokens, index, options, env, self);
      };
    },
    languageAlias: {
      "marimo-config": "toml",
    },
  },
  sitemap: {
    hostname: siteUrl,
  },
  srcDir: "../../docs",
  themeConfig: {
    editLink: {
      pattern: `${repository}/edit/main/docs/:path`,
      text: "Edit this page on GitHub",
    },
    footer: {
      message: [
        'marimo-lens is a collaboration of <a href="https://marimo.io/" target="_blank" rel="noopener noreferrer">Marimo Team</a>, <a href="https://ivia.ethz.ch/" target="_blank" rel="noopener noreferrer">ETH Zurich IVIA Lab</a>, and <a href="https://dig.cmu.edu/team" target="_blank" rel="noopener noreferrer">CMU Data Interaction Group</a>.',
        `<span class="lens-footer-links"><a href="${repository}/issues" target="_blank" rel="noopener noreferrer">Issues</a><a href="${repository}/blob/main/CONTRIBUTING.md" target="_blank" rel="noopener noreferrer">Contributing</a><a href="${repository}/blob/main/SECURITY.md" target="_blank" rel="noopener noreferrer">Security</a></span>`,
      ].join("<br>"),
      copyright:
        "Released under the Apache 2.0 License. Copyright © 2026-Present marimo-lens maintainers.",
    },
    logo: {
      alt: "marimo-lens",
      dark: "/brand/marimo-lens-lockup-horizontal-dark.svg",
      light: "/brand/marimo-lens-lockup-horizontal-light.svg",
    },
    nav: [
      { text: "Getting started", link: "/getting-started" },
      { text: "Guides", link: "/selections", activeMatch: activeIn(guides) },
      { text: "Reference", link: "/api", activeMatch: activeIn(reference) },
    ],
    outline: [2, 3],
    search: { provider: "local" },
    sidebar: [
      { text: "Start", items: start },
      { text: "Guides", items: guides },
      { text: "Reference", items: reference },
    ],
    siteTitle: false,
    socialLinks: [{ icon: "github", link: repository }],
  },
  title: "marimo-lens",
  transformPageData(pageData) {
    const pageTitle = String(pageData.frontmatter.title ?? pageData.title ?? "marimo-lens");
    const pageDescription = String(pageData.frontmatter.description ?? description);
    const pagePath =
      pageData.relativePath === "index.md" ? "" : pageData.relativePath.replace(/\.md$/, "");
    const pageUrl = new URL(pagePath, siteUrl).toString();
    const head: unknown = pageData.frontmatter.head;
    if (head !== undefined && head !== null && !Array.isArray(head)) {
      throw new Error(`Invalid frontmatter head in ${pageData.relativePath}`);
    }
    const existing: ReadonlyArray<unknown> = head ?? [];
    pageData.frontmatter.head = [
      ...existing,
      ["meta", { property: "og:title", content: pageTitle }],
      ["meta", { property: "og:description", content: pageDescription }],
      ["meta", { property: "og:url", content: pageUrl }],
      ["meta", { name: "twitter:title", content: pageTitle }],
      ["meta", { name: "twitter:description", content: pageDescription }],
    ];
  },
  vite: {
    plugins: [...llmsPlugins, localWheelPlugin, marimoVitePress({ compile, cwd: repositoryRoot })],
    publicDir,
    server: {
      allowedHosts: tailscaleUrl ? [new URL(tailscaleUrl).hostname] : [],
      host: "127.0.0.1",
      port: devPort,
      strictPort: devPort !== undefined,
    },
  },
  vue: {
    template: {
      compilerOptions: {
        isCustomElement: (tag) => tag === "marimo-mdx-island",
      },
    },
  },
});
