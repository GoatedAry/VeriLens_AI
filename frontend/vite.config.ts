import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import { loadEnv } from 'vite';
import { isPublicSupabaseKey, isPublicSupabaseUrl } from './src/auth/publicConfig';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '.', 'VITE_');
  if (env.VITE_SUPABASE_PUBLISHABLE_KEY && !isPublicSupabaseKey(env.VITE_SUPABASE_PUBLISHABLE_KEY)) {
    throw new Error('VITE_SUPABASE_PUBLISHABLE_KEY must be a Supabase publishable or legacy anon key.');
  }
  if (env.VITE_SUPABASE_URL && !isPublicSupabaseUrl(env.VITE_SUPABASE_URL)) {
    throw new Error('VITE_SUPABASE_URL must be a public Supabase endpoint without embedded credentials.');
  }

  return {
    plugins: [react()],
    esbuild: { legalComments: 'eof' },
    server: {
      port: 5173,
      proxy: {
        '/api': {
          target: 'http://127.0.0.1:8000',
          changeOrigin: true,
        },
      },
    },
    test: {
      environment: 'jsdom',
      globals: true,
      setupFiles: ['./tests/setup.ts'],
    },
  };
});
