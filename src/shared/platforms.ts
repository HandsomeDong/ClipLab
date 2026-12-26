// One list drives URL routing, the settings screen and the isolated login windows.
export const sites = {
  douyin: { name: "抖音", domain: "douyin.com", aliases: ["iesdouyin.com"], url: "https://www.douyin.com/" },
  kuaishou: { name: "快手", domain: "kuaishou.com", aliases: ["chenzhongtech.com", "chenzhongtech.cn"], url: "https://www.kuaishou.com/brilliant" },
  xiaohongshu: { name: "小红书", domain: "xiaohongshu.com", aliases: ["xhslink.com", "xhs.cn"], url: "https://www.xiaohongshu.com/login" },
  bilibili: { name: "哔哩哔哩", domain: "bilibili.com", aliases: ["b23.tv", "bili2233.cn"], url: "https://passport.bilibili.com/login" },
  tiktok: { name: "TikTok", domain: "tiktok.com", aliases: [], url: "https://www.tiktok.com/login/qrcode" }
} as const;

export type LoginPlatform = keyof typeof sites;
export type CookieKey = `${LoginPlatform}Cookie`;
export const platforms = Object.keys(sites) as LoginPlatform[];
export const cookieKey = (platform: LoginPlatform): CookieKey => `${platform}Cookie`;
export const emptyCookies = Object.fromEntries(platforms.map(id => [cookieKey(id), ""])) as Record<CookieKey, string>;

export function firstShareLink(text: string) {
  const share = text.replace(/(https?)\\:\/\//gi, "$1://");
  for (const match of share.matchAll(/https?:\/\/[^\s<>"{}|\\^\x60\[\]]+/gi)) {
    const link = match[0].replace(/[，。；！？、【】《》）』」'.,;!?)>]+$/, "");
    try {
      const url = new URL(link);
      if (url.username || url.password || url.port || /@|%/.test(link.split("/")[2])) continue;
      for (const platform of platforms) {
        const site = sites[platform];
        if ([site.domain, ...site.aliases].some(d => url.hostname === d || url.hostname.endsWith("." + d))) {
          return { platform, link };
        }
      }
    } catch {
      // Ignore malformed URLs and try the next one in the pasted share text.
    }
  }
  return null;
}
