/**
 * What is said of `:hover` is for a pointer that can hover. On a phone the browser holds on to it after a press and
 * puts it on whatever a finger starts to scroll from, so things light up under the finger and stay lit.
 */
export default function hoverOnly() {
  return {
    postcssPlugin: "havn-hover-only",
    // After everything is read, so that a rule that is put in is not looked at again.
    OnceExit(root, { AtRule }) {
      root.walkRules((rule) => {
        if (!rule.selector.includes(":hover") || rule.parent?.params === "(hover: hover)") return;
        const [hovers, others] = [[], []];
        for (const one of rule.selectors) {
          if (!one.includes(":hover")) others.push(one);
          else {
            hovers.push(one);
            // ":is(:hover, :active)" still means the other of them where nothing hovers.
            if (/:is\([^()]*:hover[^()]*\)/.test(one) && !/:hover(?![^(]*\))/.test(one)) others.push(one.replaceAll(":hover", ":not(*)"));
          }
        }
        const only = new AtRule({ name: "media", params: "(hover: hover)", source: rule.source });
        only.append(rule.clone({ selectors: hovers }));
        rule.after(only);
        if (others.length) rule.selectors = others;
        else rule.remove();
      });
    },
  };
}
hoverOnly.postcss = true;
