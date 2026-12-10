import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath, URL } from 'node:url'
import AutoImport from 'unplugin-auto-import/vite'
import Components from 'unplugin-vue-components/vite'
import { ElementPlusResolver } from 'unplugin-vue-components/resolvers'

// unplugin 的 ElementPlus 解析器会在代码转换阶段才注入这些 import，
// Vite 的依赖扫描扫不到，开发时会触发"二次预构建"。
// 显式声明后一次性预构建完成，避免运行中重构建缓存。
const elementPlusStyles = [
  'base',
  'button',
  'checkbox',
  'checkbox-group',
  'collapse',
  'collapse-item',
  'config-provider',
  'date-picker',
  'dialog',
  'drawer',
  'dropdown',
  'dropdown-item',
  'dropdown-menu',
  'empty',
  'form',
  'form-item',
  'icon',
  'input',
  'input-number',
  'option',
  'pagination',
  'radio-button',
  'radio-group',
  'select',
  'slider',
  'switch',
  'tab-pane',
  'table',
  'table-column',
  'tabs',
  'tag',
  'timeline',
  'timeline-item',
  'tooltip',
  'upload',
].map((name) => `element-plus/es/components/${name}/style/css`)

export default defineConfig(({ mode }) => {
  // 默认仍走 run_dev.py 的 8011；若手动用 uvicorn 指定了别的端口，
  // 在 frontend/.env.local 里写 VITE_API_TARGET=http://127.0.0.1:8020 即可覆盖。
  const apiTarget = loadEnv(mode, process.cwd(), 'VITE_').VITE_API_TARGET || 'http://127.0.0.1:8011'

  return {
    plugins: [
      vue(),
      AutoImport({
        resolvers: [ElementPlusResolver()],
        dts: 'src/auto-imports.d.ts',
      }),
      Components({
        resolvers: [ElementPlusResolver({ importStyle: 'css' })],
        dts: 'src/components.d.ts',
      }),
    ],
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
      },
    },
    optimizeDeps: {
      include: ['element-plus/es', ...elementPlusStyles],
    },
    server: {
      host: '127.0.0.1',
      port: 5181,
      strictPort: true,
      proxy: {
        '/api': {
          target: apiTarget,
          changeOrigin: true,
        },
        '/health': {
          target: apiTarget,
          changeOrigin: true,
        },
      },
    },
  }
})
