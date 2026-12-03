import { defineCollection } from 'astro:content';
import { glob } from 'astro/loaders';
import { docsSchema } from '@astrojs/starlight/schema';

// The repository's Markdown guides are also the site's source of truth.
export const collections = {
  docs: defineCollection({
    loader: glob({ pattern: '*.{md,mdx}', base: '..' }),
    schema: docsSchema(),
  }),
};
