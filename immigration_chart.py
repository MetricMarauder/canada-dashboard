import pandas as pd
import matplotlib.pyplot as plt
from stats_can import StatsCan

def main():
    # Create StatsCan client
    sc = StatsCan()

    # Download the table as a DataFrame using table_to_df (per docs)
    df = sc.table_to_df('1710004001')

    # Print columns for debugging
    print("DataFrame columns:", df.columns.tolist())

    # Filter data for Canada and Immigrants (update column names after printing if needed)
    # df = df[(df['GEO'] == 'Canada') & (df['International migration component'] == 'Immigrants')]

    # Convert REF_DATE to datetime (ISO format YYYY-MM-DD)
    df['REF_DATE'] = pd.to_datetime(df['REF_DATE'])

    # Filter for data from 2015-01-01 onwards
    df = df[df['REF_DATE'] >= '2015-01-01']

    # Enhanced visually appealing bar chart
    plt.style.use('seaborn-v0_8-darkgrid')
    fig, ax = plt.subplots(figsize=(14, 7))
    bars = ax.bar(df['REF_DATE'], df['VALUE'], color='#009E73', label='Immigrants')
    ax.set_title('Quarterly Immigrants to Canada (Bar Chart)', fontsize=20, fontweight='bold', color='#333333', pad=20)
    ax.set_xlabel('Quarter (Year)', fontsize=16, fontweight='bold', color='#333333')
    ax.set_ylabel('Number of Immigrants', fontsize=16, fontweight='bold', color='#333333')
    ax.tick_params(axis='x', labelsize=12, rotation=45)
    ax.tick_params(axis='y', labelsize=12)
    ax.legend(fontsize=14, loc='upper left', frameon=True, facecolor='white')
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    ax.grid(True, linestyle='--', alpha=0.7)

    # Format x-axis to show only year and quarter
    import matplotlib.dates as mdates
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.xaxis.set_minor_locator(mdates.MonthLocator(bymonth=[1,4,7,10]))
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%Y'))
    ax.xaxis.set_minor_formatter(mdates.DateFormatter('%b'))
    fig.autofmt_xdate()

    # Show value labels only for every 8th bar for clarity
    for i, bar in enumerate(bars):
        height = bar.get_height()
        if pd.notna(height) and i % 8 == 0:
            ax.annotate(f'{int(height):,}',
                        xy=(bar.get_x() + bar.get_width() / 2, height),
                        xytext=(0, 3),
                        textcoords="offset points",
                        ha='center', va='bottom', fontsize=11, color='#D55E00', fontweight='bold')

    # Set y-axis ticks to only show first quadrant
    ax.set_ylim(bottom=0)
    ax.yaxis.set_major_formatter('{x:,.0f}')

    fig.tight_layout(pad=3)
    plt.show()

if __name__ == "__main__":
    main()
