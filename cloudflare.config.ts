// Cloudflare Workers Static Assets configuration for `cf deploy ./dist`
// Docs: https://developers.cloudflare.com/cf/projects/cloudflare-config/
export default {
  worker: {
    name: "us-market-marco-dashboard",
    compatibilityDate: "2026-11-29",
    workersDev: true,
    assets: {
      htmlHandling: "auto-trailing-slash",
      notFoundHandling: "none",
    },
  },
};
