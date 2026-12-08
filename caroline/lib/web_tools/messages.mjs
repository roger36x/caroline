/** Web tool errors reach the model. Caroline sets the Conversation language in the
 * engine process environment; the Chinese text stays the source and the key. */
const EN = {
  'Caroline 会话未提供后台浏览器控制通道': 'The Caroline conversation did not provide a background browser control channel',
  'Caroline 后台浏览器不可用': 'The Caroline background browser is unavailable',
  'URL 不允许包含 userinfo': 'The URL must not contain userinfo',
  'URL 不允许包含凭证型查询参数': 'The URL must not contain credential-like query parameters',
  'URL 不能为空': 'The URL must not be empty',
  'URL 含不允许的字符': 'The URL contains disallowed characters',
  'URL 必须来自用户输入、web_search 结果或已读取页面链接': 'The URL must come from user input, web_search results or links on pages already read',
  'URL 格式无效': 'The URL format is invalid',
  'URL 目标不属于可访问的公网地址': 'The URL target is not a reachable public address',
  'robots.txt 不允许抓取该路径': 'robots.txt does not allow fetching this path',
  'robots.txt 暂不可用': 'robots.txt is temporarily unavailable',
  '公开网页工具只允许标准 HTTP(S) 端口': 'Public web tools allow only standard HTTP(S) ports',
  '公网域名没有可用地址': 'The public domain has no usable address',
  '公网域名解析失败': 'Public domain resolution failed',
  '只允许 HTTP(S) URL': 'Only HTTP(S) URLs are allowed',
  '可信公网 DNS 响应与查询不匹配': 'The trusted public DNS response does not match the query',
  '可信公网 DNS 响应无效': 'The trusted public DNS response is invalid',
  '可信公网 DNS 响应超过上限': 'The trusted public DNS response exceeds the limit',
  '可信公网 DNS 查询失败': 'The trusted public DNS query failed',
  '可信公网 DNS 查询超时': 'The trusted public DNS query timed out',
  '可信公网 DNS 解析到了受保护地址': 'Trusted public DNS resolved to a protected address',
  '可信公网 DNS 请求失败': 'The trusted public DNS request failed',
  '可信公网 DNS 读取失败': 'Reading the trusted public DNS response failed',
  '可信公网 DNS 返回无效地址': 'Trusted public DNS returned an invalid address',
  '后台搜索标签未能可靠关闭': 'The background search tab could not be closed reliably',
  '后台浏览器响应中断': 'The background browser response was interrupted',
  '后台浏览器操作超时': 'The background browser operation timed out',
  '后台浏览器没有返回租约': 'The background browser did not return a lease',
  '后台浏览器缺少操作标识': 'The background browser response lacks an operation id',
  '后台浏览器返回了无效 JSON': 'The background browser returned invalid JSON',
  '响应使用了不支持的压缩格式': 'The response uses an unsupported compression format',
  '响应压缩比超过上限': 'The response compression ratio exceeds the limit',
  '响应解压失败或超过上限': 'Decompressing the response failed or exceeded the limit',
  '响应超过压缩大小上限': 'The response exceeds the compressed size limit',
  '域名解析到了受保护地址': 'The domain resolved to a protected address',
  '域名解析返回无效地址': 'Domain resolution returned an invalid address',
  '拒绝 HTTPS 降级重定向': 'Refused a redirect that downgrades HTTPS',
  '搜索 provider 包含不允许的请求头': 'The search provider includes a disallowed request header',
  '搜索 provider 只允许 POST': 'The search provider allows only POST',
  '搜索 provider 必须提供固定编码的请求体': 'The search provider must supply a request body with a fixed encoding',
  '搜索服务响应结构无效': 'The search service response structure is invalid',
  '搜索服务要求浏览器验证': 'The search service requires browser verification',
  '搜索结果等待超时': 'Waiting for search results timed out',
  '搜索词不能为空': 'The search query must not be empty',
  '搜索词未通过公网外发策略': 'The search query did not pass the public egress policy',
  '搜索页面尚未完成导航': 'The search page has not finished navigating',
  '搜索页面尚未确认无结果': 'The search page has not confirmed that there are no results',
  '搜索页面未完成本次查询导航': 'The search page did not finish navigating for this query',
  '搜索页面离开了固定的 DuckDuckGo 域名': 'The search page left the fixed DuckDuckGo domain',
  '搜索结果包含无效 URL': 'The search results contain an invalid URL',
  '搜索服务页面结构无法识别': 'The search service page structure is not recognized',
  '搜索服务触发限流': 'The search service is rate limiting requests',
  '搜索服务拒绝自动访问': 'The search service refused automated access',
  '搜索服务暂不可用': 'The search service is temporarily unavailable',
  '搜索服务返回类型无效': 'The search service returned an invalid content type',
  '本会话网页工具调用次数超过上限': 'This conversation exceeded the web tool call limit',
  '本会话网页读取总量超过上限': 'This conversation exceeded the total web read limit',
  '本地控制通道地址无效': 'The local control channel address is invalid',
  '浏览器搜索服务响应结构无效': 'The browser search service response structure is invalid',
  '浏览器搜索页面结构无法识别': 'The browser search page structure is not recognized',
  '网络传输返回了无效响应': 'The network transport returned an invalid response',
  '网络请求失败': 'The network request failed',
  '网络请求超时': 'The network request timed out',
  '网络读取失败': 'Network read failed',
  '网页内容类型暂不支持': 'This page content type is not supported',
  '网页工具执行超时': 'The web tool timed out',
  '网页抓取深度超过上限': 'The web fetch depth exceeds the limit',
  '解压后的响应超过上限': 'The decompressed response exceeds the limit',
  '请求已取消': 'The request was cancelled',
  '重定向 URL 无效': 'The redirect URL is invalid',
  '重定向次数超过上限': 'Too many redirects',
  '重定向缺少 Location': 'The redirect has no Location header',
  '页面字符集暂不支持': 'This page character set is not supported',
  '页面需要浏览器执行 JavaScript 后读取': 'This page needs a browser to run JavaScript before it can be read',
};
const ACTIONS = {'开页': 'open', '读取': 'read', '关闭': 'close'};

export const MESSAGES_EN = EN;

/** English for a registered message when the Conversation is English. */
export function localized(message, env = process.env) {
  const text = String(message ?? '');
  if (env?.CAROLINE_PROMPT_LOCALE !== 'en' || !text) return text;
  if (Object.hasOwn(EN, text)) return EN[text];
  const unavailable = /^Caroline 后台浏览器不可用：([\s\S]*)$/.exec(text);
  if (unavailable) return `${EN['Caroline 后台浏览器不可用']}: ${unavailable[1]}`;
  const failed = /^后台浏览器(开页|读取|关闭)失败：([\s\S]*)$/.exec(text);
  if (failed) return `The background browser failed to ${ACTIONS[failed[1]]}: ${failed[2]}`;
  return text;
}
