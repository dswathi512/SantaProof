/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        // SantaProof Christmas palette
        burgundy: {
          DEFAULT: '#651C24',
          dark: '#4A1119',
          deep: '#3A0D15',
        },
        forest: {
          DEFAULT: '#174B36',
          deep: '#103A2A',
        },
        cream: '#F5EBD5',
        ivory: '#FFF8E9',
        gold: '#D6A85D',
        softred: '#B95C55',
      },
      fontFamily: {
        display: ['Fredoka', 'ui-rounded', 'system-ui', 'sans-serif'],
        body: ['"Nunito Sans"', 'ui-sans-serif', 'system-ui', 'sans-serif'],
      },
      boxShadow: {
        card: '0 10px 30px -12px rgba(26, 8, 12, 0.45)',
        lift: '0 18px 40px -14px rgba(26, 8, 12, 0.5)',
      },
    },
  },
  plugins: [],
};
