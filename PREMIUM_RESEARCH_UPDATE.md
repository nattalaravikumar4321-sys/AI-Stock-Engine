# Premium-objective research update — engine 4.0.2, interface 4.0.2-ui2

Read `TRADER_SCREENSHOT_REVIEW.md` for the screenshot evidence, limitations and selection hypotheses.

Open **Option Contract & Risk → ₹10 premium-move research**. Choose your premium-point objective, supply a hypothetical premium stop if desired, and calculate. Without refreshed matching stock-option quotes, all entry/quantity inputs are explicitly hypothetical. With quotes, freshness/session/liquidity checks run again. Numbers are scenarios, not trade instructions, target predictions or sizing recommendations.

The new calculator never sends messages, places orders, records fills, changes selection gates or alters a paper-trial configuration. Engine version and protected strategy files remain unchanged. The existing trial retains its 20% premium stop and 40% target. A separate +10-point outcome experiment needs implementation and prospective evaluation before it can replace that baseline.

The dashboard also prevents an old contract list for a different stock from being reused after editing the symbol field. Refresh quotes for the entered stock.

For an existing Windows installation, close its dashboard with Ctrl+C, back up your folder, then overlay this complete application's files onto `C:\AI-Stock-Engine`. Keep your local `.env`, access token, certificates and data folder; the distribution contains none of them. Start the dashboard using the existing launcher. No scheduler or paper-trial reset is required. This archive is a supplemental release; earlier acceptance gaps remain open.
