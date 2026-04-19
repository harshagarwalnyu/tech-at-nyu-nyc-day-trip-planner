#!/usr/bin/env python3
"""
Simple test script to verify the interactive CLI prompts work correctly.
This tests the ask_interactive_questions() function logic.
"""

from typing import Optional


def ask_interactive_questions() -> tuple[Optional[float], Optional[int]]:
    """
    Ask user for clarifying questions at the start of the CLI.
    Returns (budget, group_size) where None means use defaults.
    """
    print("\n[CYAN BOLD]Trip Details[/]\n")
    
    # Ask for group size
    print("How many people are in your group?")
    print("[DIM](Default: 1 person - just press Enter to skip)[/]")
    group_input = input("Group size: ").strip()
    group_size = None
    if group_input:
        try:
            group_size = int(group_input)
            if group_size < 1:
                print("[YELLOW]⚠ Group size must be at least 1. Using default (1).[/]")
                group_size = None
        except ValueError:
            print("[YELLOW]⚠ Invalid input. Using default (1).[/]")
            group_size = None
    
    print()
    
    # Ask for budget
    print("What's your per-person admission budget in USD?")
    print("[DIM](Default: no budget cap - just press Enter to skip)[/]")
    budget_input = input("Budget per person: ").strip()
    budget = None
    if budget_input:
        try:
            budget = float(budget_input)
            if budget < 0:
                print("[YELLOW]⚠ Budget must be non-negative. Using default (no cap).[/]")
                budget = None
        except ValueError:
            print("[YELLOW]⚠ Invalid input. Using default (no cap).[/]")
            budget = None
    
    print()
    return budget, group_size


if __name__ == "__main__":
    print("=" * 60)
    print("Testing Interactive CLI Prompts")
    print("=" * 60)
    
    budget, group = ask_interactive_questions()
    
    print("=" * 60)
    print("RESULTS:")
    print(f"  Group Size: {group or 'None (will use default: 1)'}")
    print(f"  Budget: ${budget:.2f}/person" if budget else "  Budget: None (will use default: no cap)")
    print("=" * 60)
