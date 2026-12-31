import js from '@eslint/js';
import ts from '@typescript-eslint/eslint-plugin';
import tsParser from '@typescript-eslint/parser';
import svelte from 'eslint-plugin-svelte';
import svelteParser from 'svelte-eslint-parser';
import prettier from 'eslint-config-prettier';
import globals from 'globals';

/** @type {import('eslint').Linter.Config[]} */
export default [
	js.configs.recommended,
	{
		// 程式同時跑在瀏覽器與 Node（SSR、設定檔），兩邊的全域變數都要認得
		languageOptions: {
			globals: { ...globals.browser, ...globals.node }
		}
	},
	{
		files: ['**/*.ts', '**/*.tsx', '**/*.svelte'],
		languageOptions: {
			parser: tsParser,
			parserOptions: {
				ecmaVersion: 2020,
				sourceType: 'module',
				extraFileExtensions: ['.svelte']
			}
		},
		plugins: {
			'@typescript-eslint': ts
		},
		rules: {
			...ts.configs.recommended.rules,
			'@typescript-eslint/no-unused-vars': ['warn', { argsIgnorePattern: '^_' }],
			'@typescript-eslint/no-explicit-any': 'warn',
			// TypeScript 本身就會檢查未定義的識別字與重複宣告，
			// ESLint 的版本不認得型別（例如 App、RequestInit），依 typescript-eslint 建議關閉
			'no-undef': 'off',
			'no-redeclare': 'off'
		}
	},
	{
		files: ['**/*.svelte'],
		languageOptions: {
			parser: svelteParser,
			parserOptions: {
				parser: tsParser
			}
		},
		plugins: {
			svelte
		},
		rules: {
			...svelte.configs.recommended.rules
		}
	},
	{
		// .houdini/ 與 $houdini/ 是 Houdini 產生的程式碼，不需要檢查
		ignores: ['build/', '.svelte-kit/', 'dist/', 'node_modules/', '.houdini/', '$houdini/']
	},
	prettier
];