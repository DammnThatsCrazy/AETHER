"""Every network on which Aether can check a USDC payment.

One row per network; the verifier, RPC credentials, rail matrix and asset
registry are all built from it. The contract addresses are Circle's published
ones (developers.circle.com/stablecoins/usdc-contract-addresses, read
2026-12-25). Only USDC that Circle issues is here, never a bridged copy such as
USDC.e, which is another token with another issuer.

Arc is left out: USDC is also its fee currency, so a plain send there need not
leave the token record that the check reads.
"""
from __future__ import annotations

from typing import NamedTuple


class UsdcChain(NamedTuple):
    chain: str  # CAIP-2, except for Solana, whose two networks keep the names used across Aether
    slug: str  # x402 network name
    provider: str  # credential provider id for the tenant's own RPC endpoint
    name: str
    native: str  # symbol of the coin that pays fees
    contract: str
    testnet: bool = False
    confirmations: int = 2  # deeper where blocks are known to be replaced

    @property
    def vm(self) -> str:
        return "svm" if self.chain.startswith("solana:") else "evm"


def _evm(chain_id: int, slug: str, name: str, native: str, contract: str, *, testnet: bool = False,
         confirmations: int = 2) -> UsdcChain:
    provider = "rpc_evm_" + slug.removesuffix("-mainnet").replace("-", "_")
    return UsdcChain(f"eip155:{chain_id}", slug, provider, name, native, contract, testnet, confirmations)


USDC_CHAINS: tuple[UsdcChain, ...] = (
    _evm(8453, "base-mainnet", "Base", "ETH", "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"),
    UsdcChain("solana:mainnet", "solana-mainnet", "rpc_svm_mainnet", "Solana", "SOL",
              "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", confirmations=1),
    _evm(1, "ethereum-mainnet", "Ethereum", "ETH", "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48", confirmations=12),
    _evm(42161, "arbitrum-mainnet", "Arbitrum One", "ETH", "0xaf88d065e77c8cC2239327C5EDb3A432268e5831"),
    _evm(10, "optimism-mainnet", "OP Mainnet", "ETH", "0x0b2C639c533813f4Aa9D7837CAf62653d097Ff85"),
    _evm(137, "polygon-mainnet", "Polygon PoS", "POL", "0x3c499c542cEF5E3811e1192ce70d8cC03d5c3359", confirmations=32),
    _evm(43114, "avalanche-mainnet", "Avalanche C-Chain", "AVAX", "0xB97EF9Ef8734C71904D8002F8b6Bc66Dd9c48a6E"),
    _evm(42220, "celo-mainnet", "Celo", "CELO", "0xcebA9300f2b948710d2653dD7B07f33A8B32118C"),
    _evm(81224, "codex-mainnet", "Codex", "ETH", "0xd996633a415985DBd7D6D12f4A4343E31f5037cf"),
    _evm(25, "cronos-mainnet", "Cronos", "CRO", "0x3D7F2C478aAfdB65542BCB44bCeeC05849999d2D"),
    _evm(3343, "edge-mainnet", "EDGE", "ETH", "0x98d2919b9A214E6Fa5384AC81E6864bA686Ad74c"),
    _evm(999, "hyperevm-mainnet", "HyperEVM", "HYPE", "0xb88339CB7199b77E23DB6E890353E22632Ba630f"),
    _evm(1776, "injective-mainnet", "Injective", "INJ", "0xa00C59fF5a080D2b954d0c75e46E22a0c371235a"),
    _evm(57073, "ink-mainnet", "Ink", "ETH", "0x2D270e6886d130D724215A266106e6832161EAEd"),
    _evm(59144, "linea-mainnet", "Linea", "ETH", "0x176211869cA2b568f2A7D4EE941E073a821EE1ff"),
    _evm(143, "monad-mainnet", "Monad", "MON", "0x754704Bc059F8C67012fEd69BC8A327a5aafb603"),
    _evm(2818, "morph-mainnet", "Morph", "ETH", "0xCfb1186F4e93D60E60a8bDd997427D1F33bc372B"),
    _evm(1672, "pharos-mainnet", "Pharos", "PHAROS", "0xC879C018dB60520F4355C26eD1a6D572cdAC1815"),
    _evm(9745, "plasma-mainnet", "Plasma", "XPL", "0x2d661C89D812261039AF9764eceaAee884f5F67F"),
    _evm(98866, "plume-mainnet", "Plume", "PLUME", "0x222365EF19F7947e5484218551B56bb3965Aa7aF"),
    _evm(1329, "sei-mainnet", "Sei", "SEI", "0xe15fC38F6D8c56aF07bbCBe3BAf5708A2Bf42392"),
    _evm(146, "sonic-mainnet", "Sonic", "S", "0x29219dd400f2Bf60E5a23d13Be72B486D4038894"),
    _evm(130, "unichain-mainnet", "Unichain", "ETH", "0x078D782b760474a361dDA0AF3839290b0EF57AD6"),
    _evm(480, "worldchain-mainnet", "World Chain", "ETH", "0x79A02482A880bCE3F13e09Da970dC34db4CD24d1"),
    _evm(196, "xlayer-mainnet", "X Layer", "OKB", "0xB6CEceAB302E2E4948951eE7843FC24E92933061"),
    _evm(50, "xdc-mainnet", "XDC", "XDC", "0xfA2958CB79b0491CC627c1557F441eF849Ca8eb1"),
    _evm(324, "zksync-mainnet", "ZKsync Era", "ETH", "0x1d17CBcF0D6D143135aE902365D2E5e2A16538D4"),
    _evm(84532, "base-sepolia", "Base Sepolia", "ETH", "0x036CbD53842c5426634e7929541eC2318f3dCF7e", testnet=True),
    UsdcChain("solana:devnet", "solana-devnet", "rpc_svm_devnet", "Solana Devnet", "SOL",
              "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU", testnet=True, confirmations=1),
    _evm(11155111, "ethereum-sepolia", "Ethereum Sepolia", "ETH", "0x1c7D4B196Cb0C7B01d743Fbc6116a902379C7238",
         testnet=True, confirmations=12),
    _evm(421614, "arbitrum-sepolia", "Arbitrum Sepolia", "ETH", "0x75faf114eafb1BDbe2F0316DF893fd58CE46AA4d", testnet=True),
    _evm(11155420, "optimism-sepolia", "OP Sepolia", "ETH", "0x5fd84259d66Cd46123540766Be93DFE6D43130D7", testnet=True),
    _evm(80002, "polygon-amoy", "Polygon Amoy", "POL", "0x41E94Eb019C0762f9Bfcf9Fb1E58725BfB0e7582",
         testnet=True, confirmations=32),
    _evm(43113, "avalanche-fuji", "Avalanche Fuji", "AVAX", "0x5425890298aed601595a70AB815c96711a31Bc65", testnet=True),
)
BY_CHAIN: dict[str, UsdcChain] = {c.chain: c for c in USDC_CHAINS}
UNKNOWN = "unknown"
# x402 reports name a network in several ways: a short name, or Solana by its genesis block.
_SPELLINGS = {"sepolia": "eip155:11155111"} | {name: c.chain for c in USDC_CHAINS for name in (c.chain, c.slug, c.slug.removesuffix("-mainnet"))} | {
    "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp": "solana:mainnet",
    "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1": "solana:devnet",
}


def network_id(reported: object) -> str:
    """The network a payment report names. One it leaves out is unknown, never a guess."""
    name = str(reported or "").strip()
    return _SPELLINGS.get(name) or _SPELLINGS.get(name.lower()) or name or UNKNOWN


__all__ = ["BY_CHAIN", "UNKNOWN", "USDC_CHAINS", "UsdcChain", "network_id"]
