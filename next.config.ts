import type { NextConfig } from 'next';

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // Next 16 auto-generates an AGENTS.md with upgrade instructions;
  // this repo keeps its own docs.
  agentRules: false,
};

export default nextConfig;
