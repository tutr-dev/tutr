/** Keep GitHub-friendly source links usable on the built documentation site. */
export function repositoryLinks() {
  return (tree) => {
    function visit(node) {
      if ((node.type === 'link' || node.type === 'definition') && node.url) {
        if (node.url.startsWith('../')) {
          node.url = 'https://github.com/tutr-dev/tutr/blob/main/' + node.url.slice(3);
        } else if (/^\.?\/?[\w-]+\.mdx?(?:#.*)?$/.test(node.url)) {
          const [file, hash] = node.url.replace(/^\.\//, '').split('#');
          const slug = file.replace(/\.mdx?$/, '');
          node.url = (slug === 'index' ? '/' : `/${slug}/`) + (hash ? `#${hash}` : '');
        }
      }
      node.children?.forEach(visit);
    }
    visit(tree);
  };
}
