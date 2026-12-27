"""
Data analysis module for Foreign Gifts Tracker.
Provides statistical analysis, insights, and trend detection.
"""

import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

import sqlite_utils

from foreign_gifts.normalization import normalize_country


# Use the same name and eligibility rules in rankings, counts and charts.
RECIPIENT = "replace(replace(trim(recipient_name), ', Jr.', ' Jr.'), ', Sr.', ' Sr.') COLLATE NOCASE"
NAMED = """lower(trim(recipient_name)) NOT IN (
    '', 'unknown', 'n/a', 'anonymous', 'withheld', 'an agency employee',
    'agency employee', 'not specified', 'not provided', 'redacted'
) AND recipient_name NOT LIKE '%7342%'"""
TYPE_FILTER = "(:gift_type IS NULL OR gift_type = :gift_type)"


def recipient_rankings(db, limit: int, gift_type: str | None = None):
    """Count each named recipient across titles, retaining distinct titles."""
    return db.execute(f"""
        SELECT {RECIPIENT} AS name,
               group_concat(DISTINCT nullif(trim(recipient_title), '')) AS title,
               COUNT(*) AS gift_count, round(sum(estimated_value), 2) AS total_value,
               round(avg(estimated_value), 2) AS avg_value
        FROM gifts
        WHERE {NAMED} AND {TYPE_FILTER}
        GROUP BY {RECIPIENT}
        ORDER BY gift_count DESC, name
        LIMIT :limit
    """, {"limit": limit, "gift_type": gift_type})


class GiftsAnalyzer:
    """Analyzes foreign gifts data to extract insights and patterns."""

    def __init__(self, db_path: str = "data/gifts.db"):
        """
        Initialize analyzer with database connection.

        Args:
            db_path: Path to SQLite database
        """
        self.db = sqlite_utils.Database(db_path)
        self.db.conn.row_factory = sqlite3.Row
        self.gifts_table = self.db["gifts"]

    def get_summary_statistics(self, gift_type: str | None = None) -> Dict[str, Any]:
        """Return totals and counts of distinct country labels and named recipients."""
        row = self.db.execute(f"""
            SELECT COUNT(*) AS total_gifts,
                   COUNT(estimated_value) AS gifts_with_value,
                   COUNT(*) - COUNT(estimated_value) AS gifts_without_value,
                   round(avg(estimated_value), 2) AS average_value,
                   min(estimated_value) AS min_value,
                   max(estimated_value) AS max_value,
                   round(sum(estimated_value), 2) AS total_value,
                   COUNT(DISTINCT donor_country) AS unique_countries,
                   COUNT(DISTINCT (CASE WHEN {NAMED} THEN {RECIPIENT} END) COLLATE NOCASE) AS unique_recipients
            FROM gifts WHERE {TYPE_FILTER}
        """, {"gift_type": gift_type}).fetchone()
        return dict(row)

    def get_top_donor_countries(self, limit: int = 20, gift_type: str | None = None) -> List[Dict[str, Any]]:
        """Rank normalized donor country labels by gift count."""
        rows = self.db.execute(f"""
            SELECT donor_country AS country, COUNT(*) AS gift_count,
                   round(sum(estimated_value), 2) AS total_value, round(avg(estimated_value), 2) AS avg_value
            FROM gifts
            WHERE donor_country IS NOT NULL AND {TYPE_FILTER}
            GROUP BY donor_country
            ORDER BY gift_count DESC, country
            LIMIT :limit
        """, {"limit": limit, "gift_type": gift_type})
        return [dict(row) for row in rows]

    def get_top_recipients(self, limit: int = 20, gift_type: str | None = None) -> List[Dict[str, Any]]:
        """Rank named recipients across titles, excluding anonymous placeholders."""
        return [dict(row) for row in recipient_rankings(self.db, limit, gift_type)]

    def get_most_valuable_gifts(self, limit: int = 10, gift_type: str | None = None) -> List[Dict[str, Any]]:
        """
        Get the most valuable gifts by estimated value.

        Args:
            limit: Number of gifts to return

        Returns:
            List of gift details
        """
        query = f"""
            SELECT
                recipient_name,
                recipient_title,
                donor_name,
                donor_country,
                gift_description,
                gift_type,
                estimated_value,
                received,
                disposition
            FROM gifts
            WHERE estimated_value IS NOT NULL AND {TYPE_FILTER}
            ORDER BY estimated_value DESC
            LIMIT :limit
        """

        results = []
        for row in self.db.execute(query, {"gift_type": gift_type, "limit": limit}):
            results.append(dict(row))
        return results

    def get_gifts_by_year(self) -> Dict[str, Dict[str, Any]]:
        """
        Get gift statistics grouped by year.

        Returns:
            Dictionary with year as key and statistics as value
        """
        query = """
            SELECT
                substr(received, 1, 4) as year,
                COUNT(*) as gift_count,
                SUM(estimated_value) as total_value,
                AVG(estimated_value) as avg_value
            FROM gifts
            WHERE received IS NOT NULL AND received != ''
            GROUP BY year
            ORDER BY year DESC
        """

        results = {}
        for row in self.db.execute(query):
            if row["year"]:
                results[row["year"]] = {
                    "gift_count": row["gift_count"],
                    "total_value": round(row["total_value"], 2) if row["total_value"] else None,
                    "avg_value": round(row["avg_value"], 2) if row["avg_value"] else None
                }
        return results

    def get_gift_categories(self, gift_type: str | None = None) -> Dict[str, int]:
        """
        Categorize gifts by type based on description keywords.

        Returns:
            Dictionary with category counts
        """
        categories = {
            "jewelry": ["ring", "necklace", "bracelet", "earring", "brooch", "jewelry", "jewel"],
            "art": ["painting", "sculpture", "artwork", "art", "portrait", "statue", "drawing"],
            "clothing": ["dress", "suit", "robe", "gown", "jacket", "coat", "scarf", "tie"],
            "books": ["book", "album", "manuscript", "publication"],
            "decorative": ["vase", "bowl", "plate", "plaque", "frame", "box", "crystal"],
            "watches": ["watch", "timepiece", "clock"],
            "medals": ["medal", "medallion", "coin", "token"],
            "weapons": ["sword", "dagger", "knife", "blade"],
            "musical": ["instrument", "guitar", "drum", "flute"],
            "sporting": ["ball", "jersey", "sporting", "sport"],
            "food": ["wine", "champagne", "chocolate", "tea", "coffee", "liquor", "spirits"],
            "textiles": ["rug", "carpet", "tapestry", "fabric", "textile", "blanket"],
            "electronics": ["tablet", "phone", "computer", "electronic"],
            "furniture": ["chair", "table", "desk", "furniture"],
            "religious": ["bible", "quran", "religious", "rosary", "prayer"]
        }

        category_counts = defaultdict(int)
        other_count = 0

        for gift in self.db.execute(f"SELECT gift_type, gift_description FROM gifts WHERE {TYPE_FILTER}", {"gift_type": gift_type}):
            if gift["gift_type"] == "travel":
                category_counts["travel"] += 1
                continue
            description = gift["gift_description"].lower() if gift["gift_description"] else ""
            categorized = False

            for category, keywords in categories.items():
                if any(keyword in description for keyword in keywords):
                    category_counts[category] += 1
                    categorized = True
                    break

            if not categorized:
                other_count += 1

        result = dict(category_counts)
        result["other"] = other_count

        # Sort by count
        return dict(sorted(result.items(), key=lambda x: x[1], reverse=True))

    def get_country_relationships(self, min_gifts: int = 5) -> Dict[str, List[str]]:
        """
        Find which countries give gifts to which recipients most often.

        Args:
            min_gifts: Minimum number of gifts to include relationship

        Returns:
            Dictionary mapping countries to their top recipient titles
        """
        query = f"""
            SELECT
                donor_country,
                recipient_title,
                COUNT(*) as gift_count
            FROM gifts
            WHERE donor_country IS NOT NULL
              AND recipient_title IS NOT NULL
            GROUP BY donor_country, recipient_title
            HAVING gift_count >= {min_gifts}
            ORDER BY donor_country, gift_count DESC
        """

        relationships = defaultdict(list)
        for row in self.db.execute(query):
            relationships[row["donor_country"]].append({
                "recipient_title": row["recipient_title"],
                "gift_count": row["gift_count"]
            })

        return dict(relationships)

    def get_disposition_analysis(self) -> Dict[str, Any]:
        """
        Analyze what happened to gifts (disposition).

        Returns:
            Statistics on gift dispositions
        """
        query = """
            SELECT
                disposition,
                COUNT(*) as count,
                AVG(estimated_value) as avg_value
            FROM gifts
            WHERE disposition IS NOT NULL
            GROUP BY disposition
            ORDER BY count DESC
        """

        dispositions = []
        for row in self.db.execute(query):
            dispositions.append({
                "disposition": row["disposition"],
                "count": row["count"],
                "avg_value": round(row["avg_value"], 2) if row["avg_value"] else None
            })

        return {
            "disposition_breakdown": dispositions,
            "total_dispositions": len(dispositions)
        }

    def search_gifts(
        self,
        keyword: Optional[str] = None,
        country: Optional[str] = None,
        recipient: Optional[str] = None,
        min_value: Optional[float] = None,
        max_value: Optional[float] = None,
        year: Optional[str] = None,
        gift_type: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Search for gifts with various filters.

        Args:
            keyword: Search in gift description
            country: Filter by donor country
            recipient: Filter by recipient name
            min_value: Minimum estimated value
            max_value: Maximum estimated value
            year: Filter by year received
            gift_type: Limit to travel or tangible gifts

        Returns:
            List of matching gifts
        """
        conditions = []
        params = {}

        if gift_type:
            conditions.append("gift_type = :gift_type")
            params["gift_type"] = gift_type

        if keyword:
            conditions.append("gift_description LIKE :keyword")
            params["keyword"] = f"%{keyword}%"

        if country:
            conditions.append("(donor_country LIKE :country OR donor_country_raw LIKE :raw_country)")
            params["country"] = f"%{normalize_country(country) or country}%"
            params["raw_country"] = f"%{country}%"

        if recipient:
            conditions.append("recipient_name LIKE :recipient")
            params["recipient"] = f"%{recipient}%"

        if min_value is not None:
            conditions.append("estimated_value >= :min_value")
            params["min_value"] = min_value

        if max_value is not None:
            conditions.append("estimated_value <= :max_value")
            params["max_value"] = max_value

        if year:
            conditions.append("substr(received, 1, 4) = :year")
            params["year"] = year

        where_clause = " AND ".join(conditions) if conditions else "1=1"
        query = f"SELECT * FROM gifts WHERE {where_clause} ORDER BY received DESC"

        return [dict(row) for row in self.db.execute(query, params)]

    def generate_report(self, output_path: Optional[str] = None) -> str:
        """
        Generate a comprehensive text report of insights.

        Args:
            output_path: Optional path to save report

        Returns:
            Report text
        """
        stats = self.get_summary_statistics()
        top_countries = self.get_top_donor_countries(10)
        top_recipients = self.get_top_recipients(10)
        valuable_gifts = self.get_most_valuable_gifts(5)
        categories = self.get_gift_categories()
        years = self.get_gifts_by_year()

        report = []
        report.append("=" * 80)
        report.append("FOREIGN GIFTS ANALYSIS REPORT")
        report.append("=" * 80)
        report.append("")

        # Summary statistics
        report.append("SUMMARY STATISTICS")
        report.append("-" * 80)
        report.append(f"Total Gifts: {stats['total_gifts']:,}")
        report.append(f"Gifts with Value Data: {stats['gifts_with_value']:,} ({stats['gifts_with_value']/max(stats['total_gifts'], 1)*100:.1f}%)")
        if stats['total_value']:
            report.append(f"Total Value: ${stats['total_value']:,.2f}")
        if stats['average_value']:
            report.append(f"Average Value: ${stats['average_value']:,.2f}")
        if stats['max_value']:
            report.append(f"Most Valuable Gift: ${stats['max_value']:,.2f}")
        report.append(f"Distinct Donor Country Labels: {stats['unique_countries']}")
        report.append(f"Distinct Named Recipients: {stats['unique_recipients']}")
        report.append("")

        # Top donor countries
        report.append("TOP 10 DONOR COUNTRIES")
        report.append("-" * 80)
        for i, country in enumerate(top_countries, 1):
            value_str = f"${country['total_value']:,.2f}" if country['total_value'] else "N/A"
            report.append(f"{i:2d}. {country['country']:30s} - {country['gift_count']:4d} gifts - Total: {value_str}")
        report.append("")

        # Top recipients
        report.append("TOP 10 RECIPIENTS")
        report.append("-" * 80)
        for i, recipient in enumerate(top_recipients, 1):
            value_str = f"${recipient['total_value']:,.2f}" if recipient['total_value'] else "N/A"
            report.append(f"{i:2d}. {recipient['name']:40s} - {recipient['gift_count']:4d} gifts - Total: {value_str}")
        report.append("")

        # Most valuable gifts
        report.append("MOST VALUABLE GIFTS")
        report.append("-" * 80)
        for i, gift in enumerate(valuable_gifts, 1):
            report.append(f"{i}. ${gift['estimated_value']:,.2f} - {gift['gift_description'][:60]}")
            report.append(f"   From: {gift['donor_country']} to {gift['recipient_name']}")
            report.append("")

        # Gift categories
        report.append("GIFT CATEGORIES")
        report.append("-" * 80)
        for category, count in list(categories.items())[:15]:
            report.append(f"{category.capitalize():20s}: {count:4d} gifts")
        report.append("")

        # Yearly trends
        report.append("GIFTS BY YEAR")
        report.append("-" * 80)
        for year, data in sorted(years.items(), reverse=True):
            value_str = f"${data['total_value']:,.2f}" if data['total_value'] else "N/A"
            report.append(f"{year}: {data['gift_count']:4d} gifts - Total: {value_str}")
        report.append("")

        report.append("=" * 80)

        report_text = "\n".join(report)

        if output_path:
            Path(output_path).parent.mkdir(parents=True, exist_ok=True)
            with open(output_path, 'w') as f:
                f.write(report_text)

        return report_text


def main():
    """Run analysis and generate report."""
    analyzer = GiftsAnalyzer()

    print("Generating analysis report...")
    report = analyzer.generate_report("data/analysis_report.txt")
    print(report)

    print("\n✓ Report saved to data/analysis_report.txt")


if __name__ == "__main__":
    main()
