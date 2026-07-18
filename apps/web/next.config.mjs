/** @type {import('next').NextConfig} */
const nextConfig = {
  transpilePackages: ["@bike-art/shared"],
  output: "standalone"
};

export default nextConfig;
