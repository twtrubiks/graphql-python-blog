/** 把字串裡的 HTML 特殊字元換成實體，之後才能安全地放進 {@html} */
export function escapeHtml(str: string): string {
	const map: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
	return str.replace(/[&<>"']/g, (m) => map[m]);
}

function escapeRegex(str: string): string {
	return str.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/**
 * 把 text 裡符合 query 的部分包上 <mark>，回傳可以放進 {@html} 的字串。
 *
 * 要在「原文」上比對，切成小段後各自跳脫，再包上 <mark>。
 * 如果先跳脫整段再比對，搜尋 "amp" 會命中 "&amp;" 裡的字，把實體拆壞（畫面出現 &amp; 的殘骸），
 * 反過來搜尋 "a&b" 則永遠比對不到。
 */
export function highlightText(text: string, query: string): string {
	if (!text) return '';
	const term = query?.trim();
	if (!term) return escapeHtml(text);

	// 用帶括號的 pattern 做 split，符合的部分會留在結果陣列的奇數位置
	return text
		.split(new RegExp(`(${escapeRegex(term)})`, 'gi'))
		.map((part, index) =>
			index % 2 === 1
				? `<mark class="bg-yellow-200 px-0.5 rounded">${escapeHtml(part)}</mark>`
				: escapeHtml(part)
		)
		.join('');
}
