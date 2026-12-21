import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';
import { unified } from '@astrojs/markdown-remark';
import { repositoryLinks } from './scripts/repository-links.mjs';

export default defineConfig({
  site: 'https://docs.tutr.dev',
  trailingSlash: 'always',
  markdown: { processor: unified({ remarkPlugins: [repositoryLinks] }) },
  // The shared MDX guide lives above this package's node_modules directory.
  vite: { resolve: { dedupe: ['@astrojs/starlight'] } },
  integrations: [
    starlight({
      title: 'Tutr Docs',
      description: 'Learn with Tutr, write Agent Courses, and build tutoring into your agent harness.',
      favicon: '/favicon.svg',
      logo: { src: './public/logo.svg', replacesTitle: true },
      customCss: ['./src/styles/brand.css'],
      components: {
        SiteTitle: './src/components/SiteTitle.astro',
        SocialIcons: './src/components/SocialIcons.astro',
        ThemeProvider: './src/components/ThemeProvider.astro',
        ThemeSelect: './src/components/Empty.astro',
      },
      head: [{ tag: 'meta', attrs: { name: 'theme-color', content: '#F6F3EC' } }],
      // The Done brand is paper only, so code blocks use one light theme whatever the page theme.
      expressiveCode: { themes: ['starlight-light'], useStarlightUiThemeColors: true },
      // Entry file paths are relative to this package (for example ../cli.md).
      editLink: { baseUrl: 'https://github.com/tutr-dev/tutr/edit/main/docs/site/' },
      sidebar: [
        { label: 'Start here', items: [
          { label: 'Overview', slug: '' },
          { label: 'Quickstart', slug: 'quickstart' },
          { label: 'While you learn', slug: 'learning' },
          { label: 'Course sources and GitHub', slug: 'course-sources' },
          { label: 'Troubleshooting', slug: 'troubleshooting' },
          { label: 'How Tutr works', slug: 'concepts' },
        ] },
        { label: 'Write a course', items: [
          { label: 'Your first course', slug: 'authoring' },
          { label: 'Write lessons that teach', slug: 'lessons' },
          { label: 'Preview and publish', slug: 'publishing' },
        ] },
        { label: 'Build an integration', items: [
          { label: 'SDK quickstart', slug: 'sdk-quickstart' },
        ] },
        { label: 'Reference', items: [
          { label: 'Learner CLI', slug: 'cli' },
          { label: 'Course SDK', slug: 'sdk' },
          { label: 'Session SDK', slug: 'sessions' },
          { label: 'Command adapter', slug: 'commands' },
          { label: 'Course upgrades', slug: 'upgrades' },
        ] },
        { label: 'Policies', items: [
          { label: 'Stability and versioning', slug: 'stability' },
          { label: 'Threat model', slug: 'threat-model' },
          { label: 'Host qualification', slug: 'hosts' },
        ] },
        { label: 'Resources', items: [
          { label: 'Example courses ↗', link: 'https://github.com/tutr-dev/tutr/tree/main/examples' },
          { label: 'Agent Courses ↗', link: 'https://agentcourses.org' },
        ] },
      ],
    }),
  ],
});
