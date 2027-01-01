"""
bdai.brain.words -- Word lists the Data Brain knows, and the ones it doesn't.

A model that "understands" data needs some world knowledge: that "Lisbon"
is a place and "Priya" is a first name.  Big models get this from reading
the internet.  Ours gets it from these small lists (a *gazetteer*).

There is a trap here.  If the training data were generated ONLY from the
words the model already knows, it would learn "Data Brain knows this word,
so it's a city" and fail on every city missing from the list.  So each list
is split in two:

    KNOWN_*    the model's gazetteer; a feature says "how many values are
               in it?"
    EXTRA_*    words only the training generator uses, so the model also
               learns to recognise places and names from their SHAPE
               (one or two capitalised words) and from the column header.

The hand-written evaluation in train.py then checks the model on columns
it has never seen.
"""

KNOWN_FIRST_NAMES = """
Aarav Aisha Alice Amara Amir Ana Anika Arjun Ava Ben Carlos Chen Chloe Daniel
David Diego Elena Emma Ethan Fatima Grace Hana Hiro Isabella Ivan James Jin
Joao Jose Juan Julia Kai Kenji Lars Laura Leo Liam Lucas Lucia Maria Mateo
Maya Mei Mia Mohammed Nadia Noah Nora Olivia Omar Priya Rahul Ravi Rosa Sam
Sara Sofia Tariq Tom Wei Yara Yuki Zara Zoe
""".split()

EXTRA_FIRST_NAMES = """
Abebe Adaeze Ahmed Akira Alejandro Ananya Bilal Bruno Camila Chidi Dmitri
Elif Emeka Farah Gabriel Giulia Hamza Ines Ingrid Jakub Kofi Leila Malik
Marta Nikhil Oskar Pablo Quynh Rania Santiago Selin Siddharth Thabo Uma
Valentina Wanjiru Xin Yusuf Zainab
""".split()

LAST_NAMES = """
Ahmed Ali Andersen Banerjee Bauer Brown Chen Costa Das Diaz Dubois Fischer
Garcia Gupta Hansen Hernandez Ito Jensen Johnson Khan Kim Kowalski Kumar Lee
Lopez Martin Mendes Moreau Muller Nakamura Nguyen Novak Okafor Patel Pereira
Petrov Roy Rossi Santos Schmidt Sharma Silva Singh Smith Suzuki Tanaka Taylor
Wang Williams Yilmaz Zhang
""".split()

KNOWN_PLACES = """
Amsterdam Athens Atlanta Auckland Austin Bangalore Bangkok Barcelona Beijing
Berlin Bogota Boston Brussels Budapest Cairo Chennai Chicago Copenhagen Dallas
Delhi Denver Dhaka Dubai Dublin Hamburg Helsinki Houston Istanbul Jakarta
Kolkata Lagos Lima Lisbon London Madrid Manila Melbourne Miami Milan Montreal
Moscow Mumbai Munich Nairobi Oslo Paris Prague Pune Rome Seattle Seoul
Shanghai Singapore Stockholm Sydney Tokyo Toronto Vancouver Vienna Warsaw
Zurich
Argentina Australia Austria Bangladesh Belgium Brazil Canada Chile China
Colombia Denmark Egypt Finland France Germany Greece India Indonesia Ireland
Italy Japan Kenya Mexico Netherlands Nigeria Norway Peru Philippines Poland
Portugal Spain Sweden Switzerland Thailand Turkey Ukraine Vietnam
North South East West Central Northeast Northwest Southeast Southwest
""".split() + ["New York", "San Francisco", "Los Angeles", "Hong Kong", "Cape Town",
               "Buenos Aires", "Mexico City", "Kuala Lumpur", "Rio de Janeiro",
               "United States", "United Kingdom", "South Africa", "New Zealand",
               "Saudi Arabia", "South Korea", "Sri Lanka"]

EXTRA_PLACES = """
Accra Adelaide Almaty Antwerp Asuncion Baku Belgrade Bergen Bilbao Bordeaux
Bremen Brisbane Bristol Cardiff Cebu Cork Dakar Durban Edinburgh Florence
Gdansk Geneva Glasgow Goa Graz Guadalajara Hanoi Hyderabad Indore Jaipur
Kampala Kigali Krakow Kyoto Leeds Lille Lyon Malmo Marseille Medellin Mysore
Naples Nantes Osaka Porto Quito Riga Salvador Seville Surat Tallinn Tbilisi
Turin Utrecht Valencia Vilnius Zagreb
Estonia Georgia Ghana Latvia Morocco Nepal Rwanda Senegal Uganda Uruguay
""".split() + ["Santa Cruz", "Kota Kinabalu", "Ho Chi Minh City", "Abu Dhabi",
               "Las Vegas", "Port Louis", "Costa Rica", "El Salvador"]

# Categories that are NOT places or names: departments, products, statuses...
CATEGORY_POOLS = [
    ["Sales", "Engineering", "Marketing", "Finance", "HR", "Support", "Legal", "Operations"],
    ["Laptop", "Phone", "Tablet", "Monitor", "Keyboard", "Headphones", "Camera"],
    ["Bronze", "Silver", "Gold", "Platinum"],
    ["Pending", "Shipped", "Delivered", "Cancelled", "Returned"],
    ["Low", "Medium", "High", "Critical"],
    ["Small", "Medium", "Large", "XL"],
    ["Online", "In store", "Phone", "Partner"],
    ["Card", "Cash", "Bank transfer", "Wallet"],
    ["Math", "Physics", "Chemistry", "Biology", "History", "English", "Art"],
    ["Comedy", "Drama", "Action", "Horror", "Documentary", "Romance"],
    ["Basic", "Standard", "Premium", "Enterprise"],
    ["Junior", "Mid", "Senior", "Lead", "Principal"],
    ["Breakfast", "Lunch", "Dinner", "Snack"],
    ["Red", "Blue", "Green", "Black", "White", "Silver"],
    ["Setosa", "Versicolor", "Virginica"],
    ["Full-time", "Part-time", "Contract", "Intern"],
    ["Electronics", "Clothing", "Groceries", "Books", "Toys", "Garden", "Sports"],
    ["Bug", "Feature", "Task", "Improvement"],
    ["Car", "Bus", "Bike", "Train", "Walk"],
    ["Morning", "Afternoon", "Evening", "Night"],
    ["A", "B", "C", "D", "E"],
    ["Q1", "Q2", "Q3", "Q4"],
    ["Male", "Female", "Other"],
    ["Beginner", "Intermediate", "Advanced"],
]

# Short free-text sentences (reviews, comments, notes)
TEXT_SNIPPETS = [
    "Great product, would buy again", "Arrived late but works fine",
    "The battery life is shorter than expected", "Excellent service and fast delivery",
    "Not worth the price", "Customer asked for a callback next week",
    "Meets expectations for daily use", "Screen cracked after two weeks",
    "Very helpful staff, thank you!", "Needs follow-up about the invoice",
    "Quiet, reliable and easy to set up", "Packaging was damaged on arrival",
    "Loved the colour and the fit", "Refund processed after a long wait",
    "Works as described, nothing special", "Instructions were confusing at first",
    "Best purchase this year", "The app crashes when I upload photos",
    "Delivered to the wrong address", "Good value for a family of four",
]

WORDS = """
alpha bravo cloud data delta echo field forest garden harbor island jungle
lake meadow nova orbit pixel quantum river silver storm summit tiger urban
valley violet willow
""".split()
