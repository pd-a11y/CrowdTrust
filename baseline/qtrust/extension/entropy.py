import math
from configuration import SystemModule, TerminalMessageColour, print_audit

# Calculate the Entropy Between True Vote and Fake Vote Counts
def calculate_vote_entropy(real_count, fake_count):
    total_count = real_count + fake_count
    if total_count == 0:
        return 0.0  # No entropy if no votes

    p_real = real_count / total_count
    p_fake = fake_count / total_count

    entropy = 0.0
    if p_real > 0:
        entropy -= p_real * math.log2(p_real)
    if p_fake > 0:
        entropy -= p_fake * math.log2(p_fake)

    return entropy

# Calculate the Final Adjusted Trust Index of a Tweet URL Link based on AI index, True Vote Counts, and Fake Vote Counts
def calculate_adjusted_index(ai_index, real_count, fake_count):

    total_count = real_count + fake_count
    if total_count >= 50:
        print_audit(f"{SystemModule.ENTROPY.value}", f"Enough Votes for Crowdsourcing Algorithm - {total_count} Total Votes", TerminalMessageColour.GREEN.value)
        entropy = calculate_vote_entropy(real_count, fake_count)
        vote_bias = (real_count - fake_count) / total_count
        trust_index = entropy**2 * ai_index + (1 - entropy**2) * (1 + vote_bias) * 50
        print_audit(f"{SystemModule.ENTROPY.value}", f"Trust Index Calculated - Entropy: {entropy} | Vote Bias: {vote_bias} | Trust Index: {trust_index}", TerminalMessageColour.GREEN.value)
        return trust_index
    else:
        print_audit(f"{SystemModule.ENTROPY.value}", f"Not Enough Votes for Crowdsourcing Algorithm - {total_count} Votes", TerminalMessageColour.RED.value)
        return ai_index